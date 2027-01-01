from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.agent.tools.base import ToolContext
from alice_agent.core.agent.tools.manager import ToolManager


class FakeEvent:
    def __init__(
        self,
        sender_id: str,
        *,
        umo: str = "mock:bot1:friend:user1",
        message_type: str = "friend",
    ) -> None:
        self.sender_id = sender_id
        self.unified_msg_origin = umo
        self.trace_id = "trace-test"
        self.message_obj = SimpleNamespace(message_type=message_type, message=[])
        self._extras: dict = {}

    def get_sender_id(self) -> str:
        return self.sender_id

    def get_sender_name(self) -> str:
        return self.sender_id

    def get_extra(self, key: str, default=None):
        return self._extras.get(key, default)

    def set_extra(self, key: str, value) -> None:
        self._extras[key] = value

    def get_platform_name(self) -> str:
        return "mock"

    def get_platform_id(self) -> str:
        return "bot1"


def _ctx(
    app: AliceApp,
    event: FakeEvent,
    *,
    session_id: str = "",
    workspace: Path | None = None,
) -> ToolContext:
    return ToolContext(
        event=event,
        session_id=session_id,
        config_manager=app.config_manager,
        session_store=app.store,
        provider_manager=app.provider_manager,
        cron_manager=app.cron_manager,
        workspace=workspace or Path(app.config_manager.root),
    )


@pytest.mark.asyncio
async def test_cron_self_management_creator_and_admin_ownership(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.update_section("commands", {"admin_user_ids": ["admin-user"]})
        app.config_manager.add_bot(
            {"id": "bot1", "type": "mock", "name": "Mock", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("bot1")
        tools: ToolManager = app.tool_manager
        user1 = FakeEvent("user1", umo="mock:bot1:friend:user1")
        user2 = FakeEvent("user2", umo="mock:bot1:friend:user2")
        admin = FakeEvent("admin-user", umo="mock:bot1:friend:admin-user")
        ctx1 = _ctx(app, user1)
        ctx2 = _ctx(app, user2)
        ctx_admin = _ctx(app, admin)

        created = await tools.execute(
            "create_cron_job",
            {
                "name": "用户任务",
                "schedule_type": "interval",
                "interval_seconds": 60,
                "prompt": "定时问候",
            },
            ctx1,
        )
        assert not created.is_error, created.content
        jobs = await app.store.list_cron_jobs()
        assert len(jobs) == 1
        job = jobs[0]
        assert job["created_by"] == "user1"
        assert job["target_umo"] == "mock:bot1:friend:user1"

        # Non-admin cannot target another session.
        denied_target = await tools.execute(
            "create_cron_job",
            {
                "name": "越权任务",
                "schedule_type": "interval",
                "interval_seconds": 60,
                "prompt": "x",
                "target_umo": "mock:bot1:friend:user2",
            },
            ctx1,
        )
        assert denied_target.is_error and "管理员权限" in denied_target.content

        # Other users cannot see/manage someone else's task.
        listed_user2 = await tools.execute("list_cron_jobs", {}, ctx2)
        assert "没有可管理" in listed_user2.content
        for tool_name, args in [
            ("update_cron_job", {"job_id": job["id"], "name": "hacked"}),
            ("delete_cron_job", {"job_id": job["id"]}),
            ("run_cron_job", {"job_id": job["id"]}),
        ]:
            denied = await tools.execute(tool_name, args, ctx2)
            assert denied.is_error and "无权" in denied.content

        # Creator can update/run/delete own task.
        updated = await tools.execute(
            "update_cron_job", {"job_id": job["id"], "prompt": "新的问候"}, ctx1
        )
        assert not updated.is_error, updated.content
        run = await tools.execute("run_cron_job", {"job_id": job["id"]}, ctx1)
        assert not run.is_error, run.content
        assert "[mock] 收到：新的问候" in run.content
        adapter = app.platform_manager.get_adapter("bot1")
        assert any(
            "[mock] 收到：新的问候" in str(item.get("text") or "") for item in adapter.sent_messages
        )

        # Once task supports relative delay_seconds (e.g. "1 minute later").
        once = await tools.execute(
            "create_cron_job",
            {
                "name": "一分钟后提醒",
                "schedule_type": "once",
                "delay_seconds": 60,
                "prompt": "提醒我",
            },
            ctx1,
        )
        assert not once.is_error, once.content
        once_jobs = [j for j in await app.store.list_cron_jobs() if j["name"] == "一分钟后提醒"]
        assert len(once_jobs) == 1
        assert once_jobs[0]["run_at"] and once_jobs[0]["run_at"] > 0
        assert once_jobs[0]["next_run_at"] == once_jobs[0]["run_at"]
        await app.store.delete_cron_job(once_jobs[0]["id"])

        # Admin sees all and can manage tasks created by others.
        listed_admin = await tools.execute("list_cron_jobs", {}, ctx_admin)
        assert job["id"] in listed_admin.content
        admin_update = await tools.execute(
            "update_cron_job", {"job_id": job["id"], "enabled": False}, ctx_admin
        )
        assert not admin_update.is_error, admin_update.content
        admin_delete = await tools.execute("delete_cron_job", {"job_id": job["id"]}, ctx_admin)
        assert not admin_delete.is_error, admin_delete.content
        assert await app.store.list_cron_jobs() == []
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_project_tools_reserved_path_and_ownership(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.update_section("commands", {"admin_user_ids": ["admin-user"]})
        tools: ToolManager = app.tool_manager
        user1 = FakeEvent("user1", umo="mock:bot1:friend:user1")
        user2 = FakeEvent("user2", umo="mock:bot1:friend:user2")
        admin = FakeEvent("admin-user", umo="mock:bot1:friend:admin-user")
        ctx1 = _ctx(app, user1)
        ctx2 = _ctx(app, user2)
        ctx_admin = _ctx(app, admin)

        created = await tools.execute(
            "create_project",
            {
                "name": "../../Evil 项目",
                "description": "测试项目",
                "system_prompt": "项目指令",
            },
            ctx1,
        )
        assert not created.is_error, created.content
        projects = await app.store.list_projects()
        assert len(projects) == 1
        project = projects[0]
        assert project["created_by"] == "user1"
        reserved = (tmp_path / "workspace" / "projects").resolve()
        workspace_path = (tmp_path / project["workspace_dir"]).resolve()
        assert workspace_path.is_relative_to(reserved)
        assert workspace_path.is_dir()
        assert ".." not in Path(project["workspace_dir"]).parts

        # Non-admin can only see own projects; other users cannot manage/switch.
        assert project["id"] in (await tools.execute("list_projects", {}, ctx1)).content
        assert "没有可访问" in (await tools.execute("list_projects", {}, ctx2)).content
        denied = await tools.execute(
            "update_project", {"project_id": project["id"], "name": "hack"}, ctx2
        )
        assert denied.is_error and "无权" in denied.content
        denied_switch = await tools.execute("switch_project", {"project_id": project["id"]}, ctx2)
        assert denied_switch.is_error and "无权" in denied_switch.content

        # Admin sees and manages all projects.
        assert project["id"] in (await tools.execute("list_projects", {}, ctx_admin)).content
        updated = await tools.execute(
            "update_project",
            {"project_id": project["id"], "description": "管理员更新"},
            ctx_admin,
        )
        assert not updated.is_error, updated.content

        # Switch project binds the current session; next turn uses its workspace.
        session = await app.store.get_or_create_session(
            user1.unified_msg_origin, platform="mock", adapter_id="bot1"
        )
        ctx1_session = _ctx(app, user1, session_id=session["id"])
        switched = await tools.execute(
            "switch_project", {"project_id": project["id"]}, ctx1_session
        )
        assert not switched.is_error, switched.content
        refreshed = await app.store.get_session(session["id"])
        assert refreshed and refreshed["project_id"] == project["id"]
        cleared = await tools.execute("switch_project", {"project_id": "none"}, ctx1_session)
        assert not cleared.is_error, cleared.content
        refreshed = await app.store.get_session(session["id"])
        assert refreshed and refreshed["project_id"] == ""

        # Reserved root cannot be configured to escape the workspace.
        app.config_manager.update_section(
            "projects", {"agent_workspace_root": "../outside-projects"}
        )
        escaped = await tools.execute("create_project", {"name": "escape"}, ctx1)
        assert escaped.is_error and "预留根目录" in escaped.content
        assert not (tmp_path.parent / "outside-projects").exists()

        # Creator/admin can delete.
        deleted = await tools.execute("delete_project", {"project_id": project["id"]}, ctx1_session)
        assert not deleted.is_error, deleted.content
        assert await app.store.list_projects() == []
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_admin_file_write_edit_permission_and_safety(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.update_section("commands", {"admin_user_ids": ["admin-user"]})
        tools: ToolManager = app.tool_manager
        user_ctx = _ctx(app, FakeEvent("user1"))
        admin_ctx = _ctx(app, FakeEvent("admin-user"))

        denied = await tools.execute(
            "write_file", {"path": "out/report.md", "content": "hi"}, user_ctx
        )
        assert denied.is_error and "管理员权限" in denied.content
        denied_edit = await tools.execute(
            "edit_file",
            {"path": "out/report.md", "old_text": "hi", "new_text": "bye"},
            user_ctx,
        )
        assert denied_edit.is_error and "管理员权限" in denied_edit.content

        written = await tools.execute(
            "write_file", {"path": "out/report.md", "content": "hello world\nhello"}, admin_ctx
        )
        assert not written.is_error, written.content
        target = tmp_path / "out" / "report.md"
        assert target.read_text(encoding="utf-8") == "hello world\nhello"

        too_many = await tools.execute(
            "edit_file",
            {"path": "out/report.md", "old_text": "hello", "new_text": "hi"},
            admin_ctx,
        )
        assert too_many.is_error and "2 处" in too_many.content
        edited = await tools.execute(
            "edit_file",
            {
                "path": "out/report.md",
                "old_text": "hello",
                "new_text": "hi",
                "replace_all": True,
            },
            admin_ctx,
        )
        assert not edited.is_error, edited.content
        assert target.read_text(encoding="utf-8") == "hi world\nhi"

        protected = await tools.execute(
            "write_file", {"path": ".env", "content": "SECRET=1"}, admin_ctx
        )
        assert protected.is_error and "受保护" in protected.content
        traversal = await tools.execute(
            "write_file", {"path": "../outside.txt", "content": "x"}, admin_ctx
        )
        assert traversal.is_error
        assert not (tmp_path.parent / "outside.txt").exists()

        audit = await app.store.list_audit_logs(action="agent_write_file")
        assert audit and audit[0]["target"] == "out/report.md"
    finally:
        await app.stop()
