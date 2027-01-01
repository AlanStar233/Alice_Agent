const { app, BrowserWindow, Menu, Tray, dialog, ipcMain, nativeImage, shell } = require('electron')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const net = require('node:net')
const path = require('node:path')

const APP_NAME = 'Alice Agent'
let mainWindow = null
let tray = null
let backendProcess = null
let backendUrl = ''
let backendPort = 0
let quitting = false
let starting = false

function resolveProfileArg() {
  const raw = process.argv.find((arg) => arg.startsWith('--profile='))
  if (!raw) return ''
  const value = raw.slice('--profile='.length).trim().replace(/[^\w\-\u4e00-\u9fff]/g, '')
  return value.slice(0, 40)
}

const activeProfile = resolveProfileArg()
if (activeProfile) {
  const baseData = app.getPath('userData')
  app.setPath('userData', path.join(baseData, 'profiles', activeProfile))
}
const DISPLAY_APP_NAME = activeProfile ? `${APP_NAME} (${activeProfile})` : APP_NAME

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
}

function logDir() {
  const dir = path.join(app.getPath('userData'), 'logs')
  fs.mkdirSync(dir, { recursive: true })
  return dir
}

function dataRoots() {
  const home = app.getPath('userData')
  const root = path.join(home, 'workspace')
  const data = path.join(home, 'data')
  fs.mkdirSync(root, { recursive: true })
  fs.mkdirSync(data, { recursive: true })
  return { root, data }
}

function backendCommand() {
  const exeName = process.platform === 'win32' ? 'AliceAgentBackend.exe' : 'AliceAgentBackend'
  const packaged = path.join(process.resourcesPath, 'backend', exeName)
  if (fs.existsSync(packaged)) {
    return { command: packaged, argsPrefix: [] }
  }
  // Development mode: prefer local virtualenv entrypoint.
  const repoRoot = path.resolve(__dirname, '..')
  const venvBin =
    process.platform === 'win32'
      ? path.join(repoRoot, '.venv', 'Scripts', 'alice-agent.exe')
      : path.join(repoRoot, '.venv', 'bin', 'alice-agent')
  if (fs.existsSync(venvBin)) {
    return { command: venvBin, argsPrefix: ['desktop'], cwd: repoRoot }
  }
  return { command: 'python', argsPrefix: ['-m', 'alice_agent', 'desktop'], cwd: repoRoot }
}

function canBindPort(port) {
  return new Promise((resolve) => {
    const server = net.createServer()
    server.once('error', () => resolve(false))
    server.once('listening', () => {
      server.close(() => resolve(true))
    })
    server.listen(port, '127.0.0.1')
  })
}

async function findFreePort(preferred = 6185) {
  for (let offset = 0; offset < 20; offset += 1) {
    const port = preferred + offset
    if (port > 65535) break
    // Never attach to an existing Alice Agent service; the desktop shell owns its backend/data dir.
    if (await checkHealth(port)) continue
    if (await canBindPort(port)) return port
  }
  throw new Error(`无法找到可用端口（从 ${preferred} 开始）`)
}

function checkHealth(port) {
  return new Promise((resolve) => {
    const req = http.get(
      { host: '127.0.0.1', port, path: '/api/v1/health', timeout: 1200 },
      (res) => {
        res.resume()
        resolve(res.statusCode === 200)
      },
    )
    req.on('timeout', () => {
      req.destroy()
      resolve(false)
    })
    req.on('error', () => resolve(false))
  })
}

async function waitForHealth(port, timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (await checkHealth(port)) return true
    if (backendProcess && backendProcess.exitCode !== null) return false
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  return false
}

async function startBackend() {
  if (starting) return
  starting = true
  try {
    const { root, data } = dataRoots()
    backendPort = await findFreePort(6185)
    backendUrl = `http://127.0.0.1:${backendPort}`
    const logFile = path.join(logDir(), 'backend.log')
    const logFd = fs.openSync(logFile, 'a')
    const { command, argsPrefix, cwd } = backendCommand()
    const args = [
      ...argsPrefix,
      '--root',
      root,
      '--data-dir',
      data,
      '--port',
      String(backendPort),
      '--no-browser',
      '--no-window',
    ]
    backendProcess = spawn(command, args, {
      cwd: cwd || path.dirname(command),
      env: {
        ...process.env,
        ALICE_AGENT_DESKTOP_MANAGED: '1',
        PYTHONUNBUFFERED: '1',
      },
      windowsHide: true,
      stdio: ['ignore', logFd, logFd],
    })
    backendProcess.on('exit', (code, signal) => {
      backendProcess = null
      if (!quitting && mainWindow && !mainWindow.isDestroyed()) {
        dialog.showErrorBox(
          'Alice Agent 服务已退出',
          `本地服务意外退出（code=${code ?? '-'}, signal=${signal ?? '-'}）。\n日志：${logFile}`,
        )
        mainWindow.hide()
      }
    })
    const ready = await waitForHealth(backendPort)
    if (!ready) {
      throw new Error(`本地服务启动超时。请查看日志：${logFile}`)
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      await mainWindow.loadURL(backendUrl)
      mainWindow.show()
    } else {
      createMainWindow()
    }
  } catch (error) {
    dialog.showErrorBox('Alice Agent 启动失败', String(error?.message || error))
    if (!quitting) app.quit()
  } finally {
    starting = false
  }
}

async function restartBackend() {
  if (starting) return
  if (backendProcess) {
    const old = backendProcess
    backendProcess = null
    try {
      old.kill()
    } catch {
      // ignore
    }
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  await startBackend()
  updateTrayMenu()
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 860,
    minWidth: 980,
    minHeight: 640,
    title: DISPLAY_APP_NAME,
    icon: path.join(__dirname, 'assets', 'icon.png'),
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  })
  mainWindow.once('ready-to-show', () => mainWindow.show())
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith(backendUrl)) return { action: 'allow' }
    shell.openExternal(url)
    return { action: 'deny' }
  })
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(backendUrl)) {
      event.preventDefault()
      shell.openExternal(url)
    }
  })
  mainWindow.on('close', (event) => {
    if (!quitting) {
      event.preventDefault()
      mainWindow.hide()
    }
  })
  if (backendUrl) {
    mainWindow.loadURL(backendUrl)
  }
}

function trayImage() {
  const imagePath = path.join(__dirname, 'assets', 'icon.png')
  const image = nativeImage.createFromPath(imagePath)
  return image.resize({ width: 18, height: 18 })
}

function updateTrayMenu() {
  if (!tray) return
  tray.setContextMenu(
    Menu.buildFromTemplate([
      {
        label: '打开管理台',
        click: () => {
          if (!mainWindow || mainWindow.isDestroyed()) createMainWindow()
          else {
            mainWindow.show()
            mainWindow.focus()
          }
        },
      },
      { label: '重启本地服务', click: () => restartBackend() },
      { label: '检查更新', click: () => checkForUpdates() },
      {
        label: '打开数据目录',
        click: () => shell.openPath(dataRoots().data),
      },
      { type: 'separator' },
      {
        label: '退出 Alice Agent',
        click: () => {
          quitting = true
          app.quit()
        },
      },
    ]),
  )
}

function compareVersions(a, b) {
  const left = String(a || '')
    .replace(/^v/, '')
    .split('.')
    .map((part) => parseInt(part, 10) || 0)
  const right = String(b || '')
    .replace(/^v/, '')
    .split('.')
    .map((part) => parseInt(part, 10) || 0)
  for (let i = 0; i < Math.max(left.length, right.length, 3); i += 1) {
    const diff = (left[i] || 0) - (right[i] || 0)
    if (diff !== 0) return diff > 0 ? 1 : -1
  }
  return 0
}

async function checkForUpdates() {
  const repo = String(process.env.ALICE_AGENT_UPDATE_REPO || '').trim()
  if (!repo) {
    await dialog.showMessageBox({
      type: 'info',
      title: '检查更新',
      message: '尚未配置更新源',
      detail:
        '设置环境变量 ALICE_AGENT_UPDATE_REPO=owner/repo 后，可从 GitHub Releases 检查新版本。',
    })
    return
  }
  try {
    const response = await fetch(`https://api.github.com/repos/${repo}/releases/latest`, {
      headers: { Accept: 'application/vnd.github+json', 'User-Agent': 'Alice-Agent-Desktop' },
    })
    if (!response.ok) throw new Error(`GitHub API HTTP ${response.status}`)
    const release = await response.json()
    const latest = String(release.tag_name || '').replace(/^v/, '')
    const current = app.getVersion()
    if (latest && compareVersions(latest, current) > 0) {
      const { response: action } = await dialog.showMessageBox({
        type: 'info',
        title: '发现新版本',
        message: `发现新版本 v${latest}（当前 v${current}）`,
        detail: String(release.body || '').slice(0, 800),
        buttons: ['打开下载页面', '稍后'],
        defaultId: 0,
        cancelId: 1,
      })
      if (action === 0 && release.html_url) await shell.openExternal(String(release.html_url))
    } else {
      await dialog.showMessageBox({
        type: 'info',
        title: '检查更新',
        message: `当前已是最新版本 v${current}`,
      })
    }
  } catch (error) {
    await dialog.showMessageBox({
      type: 'error',
      title: '检查更新失败',
      message: String(error?.message || error),
    })
  }
}

function setupTray() {
  if (tray) return
  try {
    tray = new Tray(trayImage())
    tray.setToolTip(DISPLAY_APP_NAME)
    tray.on('double-click', () => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.show()
        mainWindow.focus()
      }
    })
    updateTrayMenu()
  } catch (error) {
    console.warn('Failed to create tray:', error)
  }
}

function setupAppMenu() {
  if (process.platform !== 'darwin') {
    Menu.setApplicationMenu(null)
    return
  }
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      {
        label: APP_NAME,
        submenu: [
          { label: `关于 ${APP_NAME}`, role: 'about' },
          { type: 'separator' },
          { label: '重启本地服务', click: () => restartBackend() },
          { label: '检查更新', click: () => checkForUpdates() },
          { label: '打开数据目录', click: () => shell.openPath(dataRoots().data) },
          { type: 'separator' },
          { label: '退出', accelerator: 'Command+Q', click: () => { quitting = true; app.quit() } },
        ],
      },
      { label: '编辑', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
      { label: '窗口', submenu: [{ role: 'minimize' }, { role: 'zoom' }, { role: 'front' }] },
    ]),
  )
}

ipcMain.handle('desktop:get-info', () => ({
  url: backendUrl,
  port: backendPort,
  dataDir: dataRoots().data,
  version: app.getVersion(),
}))
ipcMain.handle('desktop:restart-backend', async () => {
  await restartBackend()
  return { ok: true, url: backendUrl }
})
ipcMain.handle('desktop:open-data-dir', () => shell.openPath(dataRoots().data))

app.on('second-instance', () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore()
    mainWindow.show()
    mainWindow.focus()
  }
})

app.whenReady().then(async () => {
  app.setName(DISPLAY_APP_NAME)
  setupAppMenu()
  createMainWindow()
  setupTray()
  await startBackend()
  app.on('activate', () => {
    if (!mainWindow || mainWindow.isDestroyed()) createMainWindow()
    else {
      mainWindow.show()
      mainWindow.focus()
    }
  })
})

app.on('before-quit', () => {
  quitting = true
  if (backendProcess) {
    try {
      backendProcess.kill()
    } catch {
      // ignore
    }
  }
  if (tray) {
    tray.destroy()
    tray = null
  }
})

app.on('window-all-closed', () => {
  if (!quitting) return
  app.quit()
})
