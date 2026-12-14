/** Matches a file against an `<input accept>` value: extensions, exact MIME types, and `type/*`. */
export function matchesAccept(file: File, accept: string | undefined) {
  if (!accept) return true
  const rules = accept
    .split(',')
    .map((rule) => rule.split(';', 1)[0]?.trim().toLowerCase() ?? '')
    .filter(Boolean)
  if (!rules.length) return true
  const name = file.name.toLowerCase()
  const type = file.type.split(';', 1)[0]?.trim().toLowerCase() ?? ''
  return rules.some((rule) => {
    if (rule === '*/*') return true
    if (rule.startsWith('.')) return name.endsWith(rule)
    if (rule.endsWith('/*')) return type.startsWith(rule.slice(0, -1))
    return type === rule
  })
}

/** Extracts dropped files without descending into folders, skipping dropped directories. */
export function extractDroppedFiles(dataTransfer: DataTransfer): File[] {
  const items = dataTransfer.items
  if (!items?.length) return Array.from(dataTransfer.files)
  const fileItems = Array.from(items).filter((item) => item.kind === 'file')
  if (!fileItems.length) return Array.from(dataTransfer.files)
  const hasEntryCheck = fileItems.some((item) => typeof item.webkitGetAsEntry === 'function')
  if (!hasEntryCheck) return Array.from(dataTransfer.files)
  const files: File[] = []
  let skippedDirectory = false
  for (const item of fileItems) {
    const entry = item.webkitGetAsEntry?.()
    if (entry?.isDirectory) {
      skippedDirectory = true
      continue
    }
    const file = item.getAsFile?.()
    if (file) files.push(file)
  }
  if (!files.length && !skippedDirectory) return Array.from(dataTransfer.files)
  return files
}

function readDirectory(directory: FileSystemDirectoryEntry): Promise<FileSystemEntry[]> {
  const reader = directory.createReader()
  const entries: FileSystemEntry[] = []
  return new Promise((resolve) => {
    const readBatch = () => {
      reader.readEntries(
        (batch) => {
          if (!batch.length) {
            resolve(entries)
            return
          }
          entries.push(...batch)
          readBatch()
        },
        () => resolve(entries),
      )
    }
    readBatch()
  })
}

async function readEntry(entry: FileSystemEntry): Promise<File[]> {
  if (entry.isFile) {
    return new Promise((resolve) => {
      ;(entry as FileSystemFileEntry).file(
        (file) => resolve([file]),
        () => resolve([]),
      )
    })
  }
  if (entry.isDirectory) {
    const children = await readDirectory(entry as FileSystemDirectoryEntry)
    const files = await Promise.all(children.map(readEntry))
    return files.flat()
  }
  return []
}

/** Reads dropped items, replacing each folder with the files inside it. */
export async function expandDataTransferItems(items: DataTransferItemList): Promise<File[]> {
  const sources = Array.from(items)
    .filter((item) => item.kind === 'file')
    .map((item) => {
      const entry = item.webkitGetAsEntry?.()
      if (entry) return { kind: 'entry' as const, entry }
      const file = item.getAsFile()
      return file ? { kind: 'file' as const, file } : null
    })
  const files = await Promise.all(
    sources.map(async (source) => {
      if (!source) return []
      if (source.kind === 'file') return [source.file]
      return readEntry(source.entry)
    }),
  )
  return files.flat()
}
