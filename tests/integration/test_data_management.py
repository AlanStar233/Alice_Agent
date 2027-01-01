from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


def test_data_export_import_and_cache_cleanup(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        umo = "mock:backup-bot:friend:u1"
        client.put("/api/v1/aliases", json={"umo": umo, "alias": "备份前别名"})

        # Seed cache files in several categories.
        data_dir = tmp_path / "data"
        (data_dir / "temp" / "tool_results").mkdir(parents=True, exist_ok=True)
        (data_dir / "temp" / "tool_results" / "big.txt").write_text("x" * 100, encoding="utf-8")
        (data_dir / "downloads").mkdir(parents=True, exist_ok=True)
        (data_dir / "downloads" / "video.mp4").write_bytes(b"v" * 50)
        (data_dir / "public" / "tok").mkdir(parents=True, exist_ok=True)
        (data_dir / "public" / "tok" / "img.png").write_bytes(b"p" * 30)
        (data_dir / "backups").mkdir(parents=True, exist_ok=True)
        for idx in range(5):
            backup = data_dir / "backups" / f"backup_{idx}.zip"
            backup.write_bytes(b"b" * 10)
            # Ensure distinct mtimes so cleanup keeps the 3 newest.
            ts = time.time() + idx
            import os

            os.utime(backup, (ts, ts))

        storage = client.get("/api/v1/data/storage").json()["data"]
        by_key = {row["key"]: row for row in storage["categories"]}
        assert by_key["temp"]["files"] == 1
        assert by_key["downloads"]["bytes"] == 50
        assert by_key["backups"]["files"] == 5
        assert by_key["incoming"]["readonly"] is True

        cleanup_items = client.get("/api/v1/data/cleanup/items").json()["data"]
        item_paths = {row["path"] for row in cleanup_items["items"]}
        assert "temp/tool_results/big.txt" in item_paths
        assert "downloads/video.mp4" in item_paths
        assert "public/tok/img.png" in item_paths
        assert cleanup_items["total_files"] >= 8
        selected_cleanup = client.post(
            "/api/v1/data/cleanup",
            json={"paths": ["temp/tool_results/big.txt"]},
        ).json()["data"]
        assert selected_cleanup["removed_files"] == 1
        assert not (data_dir / "temp" / "tool_results" / "big.txt").exists()
        assert (data_dir / "downloads" / "video.mp4").exists()
        forbidden = client.post("/api/v1/data/cleanup", json={"paths": ["config/config.yaml"]})
        assert forbidden.status_code == 422

        cleanup = client.post(
            "/api/v1/data/cleanup",
            json={"targets": ["temp", "downloads", "public", "backups"]},
        ).json()["data"]
        assert cleanup["removed_files"] >= 4
        assert cleanup["freed_bytes"] > 0
        assert not (data_dir / "temp" / "tool_results" / "big.txt").exists()
        assert not (data_dir / "downloads" / "video.mp4").exists()
        assert not (data_dir / "public" / "tok" / "img.png").exists()
        remaining_backups = list((data_dir / "backups").glob("*.zip"))
        assert len(remaining_backups) == 3

        bad_target = client.post("/api/v1/data/cleanup", json={"targets": ["incoming"]})
        assert bad_target.status_code == 422

        # Export category options and selective export preview.
        context_dir = data_dir / "context_files"
        context_dir.mkdir(parents=True, exist_ok=True)
        (context_dir / "AGENTS.md").write_text("rules", encoding="utf-8")
        # Content preview for export files, config masking, images and database.
        ctx_preview = client.get(
            "/api/v1/data/preview", params={"path": "context_files/AGENTS.md"}
        ).json()["data"]
        assert ctx_preview["kind"] in {"text", "markdown"}
        assert "rules" in ctx_preview["content"]
        secret_value = str(app.config_manager.get("server.secret_key") or "")
        config_preview = client.get(
            "/api/v1/data/preview", params={"path": "config/config.yaml"}
        ).json()["data"]
        assert config_preview["kind"] == "yaml"
        assert "********" in config_preview["content"]
        if secret_value:
            assert secret_value not in config_preview["content"]
        incoming_img = data_dir / "incoming" / "preview.png"
        incoming_img.parent.mkdir(parents=True, exist_ok=True)
        incoming_img.write_bytes(b"\x89PNG\r\n\x1a\npreview")
        img_preview = client.get(
            "/api/v1/data/preview", params={"path": "incoming/preview.png"}
        ).json()["data"]
        assert img_preview["kind"] == "image"
        assert img_preview["content"].startswith("data:image/png;base64,")
        db_preview = client.get("/api/v1/data/preview", params={"path": "alice.db"}).json()["data"]
        assert db_preview["kind"] == "database"
        assert "sessions" in db_preview["tables"]
        assert (
            client.get("/api/v1/data/preview", params={"path": "config/../alice.db"}).status_code
            == 422
        )

        options = client.get("/api/v1/data/export/options").json()["data"]
        option_keys = {row["key"] for row in options}
        assert {"config", "database", "context_files", "incoming", "downloads"} <= option_keys
        assert any(
            item["path"] == "context_files/AGENTS.md"
            for row in options
            if row["key"] == "context_files"
            for item in row["items"]
        )
        selective = client.get("/api/v1/data/export", params={"categories": "config,database"})
        assert selective.status_code == 200
        with zipfile.ZipFile(io.BytesIO(selective.content)) as zf:
            names = set(zf.namelist())
            assert "config/config.yaml" in names
            assert "alice.db" in names
            assert "context_files/AGENTS.md" not in names
        bad_export = client.get("/api/v1/data/export", params={"categories": "temp"})
        assert bad_export.status_code == 422

        # Export a full backup archive.
        export_res = client.get("/api/v1/data/export")
        assert export_res.status_code == 200
        assert export_res.headers["content-type"] == "application/zip"
        archive_bytes = export_res.content
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            names = set(zf.namelist())
            assert "manifest.json" in names
            assert "config/config.yaml" in names
            assert "alice.db" in names
            assert "context_files/AGENTS.md" in names
            assert "temp/big.txt" not in names

        preview = client.post(
            "/api/v1/data/import/preview",
            content=archive_bytes,
            headers={"Content-Type": "application/zip"},
        )
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()["data"]
        preview_keys = {row["key"] for row in preview_data["categories"]}
        assert {"config", "database", "context_files"} <= preview_keys
        assert preview_data["manifest"]["format"] == "alice-agent-data"
        assert preview_data["total_files"] >= 3

        import_ctx_preview = client.post(
            "/api/v1/data/import/preview-content",
            params={"path": "context_files/AGENTS.md"},
            content=archive_bytes,
            headers={"Content-Type": "application/zip"},
        )
        assert import_ctx_preview.status_code == 200
        assert "rules" in import_ctx_preview.json()["data"]["content"]
        import_db_preview = client.post(
            "/api/v1/data/import/preview-content",
            params={"path": "alice.db"},
            content=archive_bytes,
            headers={"Content-Type": "application/zip"},
        ).json()["data"]
        assert import_db_preview["kind"] == "database"
        assert "sessions" in import_db_preview["tables"]
        bad_import_preview = client.post(
            "/api/v1/data/import/preview-content",
            params={"path": "temp/x.txt"},
            content=archive_bytes,
            headers={"Content-Type": "application/zip"},
        )
        assert bad_import_preview.status_code == 422

        # Change config after export, then import only the config category.
        client.put("/api/v1/aliases", json={"umo": umo, "alias": "导出后修改"})
        assert client.get("/api/v1/aliases").json()["data"][umo] == "导出后修改"
        import_res = client.post(
            "/api/v1/data/import",
            params={"categories": "config"},
            content=archive_bytes,
            headers={"Content-Type": "application/zip"},
        )
        assert import_res.status_code == 200, import_res.text
        imported = import_res.json()["data"]
        assert imported["imported"] is True
        assert imported["restart_required"] is True
        assert imported["replaced"] == ["config"]
        assert Path(imported["backup_path"]).is_file()
        # Imported config is reloaded from disk and restored.
        aliases = client.get("/api/v1/aliases").json()["data"]
        assert aliases[umo] == "备份前别名"
        # Store reopened and remains usable.
        assert client.get("/api/v1/sessions").status_code == 200

        invalid = client.post(
            "/api/v1/data/import",
            content=b"not a zip",
            headers={"Content-Type": "application/zip"},
        )
        assert invalid.status_code == 422
