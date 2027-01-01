export interface PickedFolderFile {
  path: string
  content_base64: string
}

export interface PickedFolder {
  folder_name: string
  files: PickedFolderFile[]
}

const IGNORED_NAMES = new Set([
  '.git',
  'node_modules',
  '.venv',
  '__pycache__',
  '.pytest_cache',
  '.ruff_cache',
  '.DS_Store',
  'Thumbs.db',
])
const MAX_FILES = 300
const MAX_FILE_SIZE = 2_000_000
const MAX_TOTAL_SIZE = 20_000_000

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer)
  const chunkSize = 0x8000
  const parts: string[] = []
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const chunk = bytes.subarray(i, i + chunkSize)
    parts.push(String.fromCharCode(...Array.from(chunk)))
  }
  return btoa(parts.join(''))
}

async function readFileAsBase64(file: File): Promise<string> {
  return arrayBufferToBase64(await file.arrayBuffer())
}

async function pickWithDirectoryPicker(): Promise<PickedFolder | null> {
  const picker = (window as unknown as { showDirectoryPicker?: any }).showDirectoryPicker
  const handle = await picker({ mode: 'read' })
  const files: PickedFolderFile[] = []
  let totalSize = 0

  async function walk(dirHandle: any, prefix: string): Promise<void> {
    for await (const entry of dirHandle.values()) {
      if (IGNORED_NAMES.has(entry.name)) continue
      const relPath = prefix ? `${prefix}/${entry.name}` : entry.name
      if (entry.kind === 'directory') {
        await walk(entry, relPath)
      } else if (entry.kind === 'file') {
        const file: File = await entry.getFile()
        if (file.size > MAX_FILE_SIZE) {
          throw new Error(`文件过大（最多 2MB）: ${relPath}`)
        }
        totalSize += file.size
        if (totalSize > MAX_TOTAL_SIZE) {
          throw new Error('所选文件夹总大小超过 20MB 限制')
        }
        if (files.length >= MAX_FILES) {
          throw new Error(`文件数量超过 ${MAX_FILES} 个限制`)
        }
        files.push({ path: relPath, content_base64: await readFileAsBase64(file) })
      }
    }
  }

  await walk(handle, '')
  if (!files.length) {
    throw new Error('所选文件夹为空或不包含可导入的文件')
  }
  return { folder_name: String(handle.name || 'skills'), files }
}

function pickWithFileInput(): Promise<PickedFolder | null> {
  return new Promise((resolve, reject) => {
    const input = document.createElement('input')
    input.type = 'file'
    input.multiple = true
    input.setAttribute('webkitdirectory', '')
    input.setAttribute('directory', '')
    input.style.display = 'none'
    document.body.appendChild(input)

    let settled = false
    const cleanup = () => {
      if (input.parentNode) input.parentNode.removeChild(input)
    }
    const finish = (value: PickedFolder | null) => {
      if (settled) return
      settled = true
      cleanup()
      resolve(value)
    }
    const fail = (err: unknown) => {
      if (settled) return
      settled = true
      cleanup()
      reject(err)
    }

    input.addEventListener('cancel', () => finish(null))
    input.addEventListener('change', async () => {
      try {
        const selected = Array.from(input.files || [])
        if (!selected.length) {
          finish(null)
          return
        }
        const firstPath = (selected[0] as any).webkitRelativePath || selected[0].name
        const folderName = firstPath.split('/')[0] || 'skills'
        const files: PickedFolderFile[] = []
        let totalSize = 0
        for (const file of selected) {
          const rel = ((file as any).webkitRelativePath || file.name) as string
          const parts = rel.split('/')
          if (parts.length > 1) parts.shift()
          const path = parts.join('/')
          if (path.split('/').some((part) => IGNORED_NAMES.has(part))) continue
          if (!path) continue
          if (file.size > MAX_FILE_SIZE) {
            throw new Error(`文件过大（最多 2MB）: ${path}`)
          }
          totalSize += file.size
          if (totalSize > MAX_TOTAL_SIZE) {
            throw new Error('所选文件夹总大小超过 20MB 限制')
          }
          if (files.length >= MAX_FILES) {
            throw new Error(`文件数量超过 ${MAX_FILES} 个限制`)
          }
          files.push({ path, content_base64: await readFileAsBase64(file) })
        }
        if (!files.length) {
          fail(new Error('所选文件夹为空或不包含可导入的文件'))
          return
        }
        finish({ folder_name: folderName, files })
      } catch (err) {
        fail(err)
      }
    })
    input.click()
  })
}

/** Open the browser's native folder picker and read its files as base64. */
export async function pickFolderFromBrowser(): Promise<PickedFolder | null> {
  try {
    if (typeof (window as any).showDirectoryPicker === 'function') {
      return await pickWithDirectoryPicker()
    }
    return await pickWithFileInput()
  } catch (err: any) {
    if (err?.name === 'AbortError') return null
    throw err
  }
}
