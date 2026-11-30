/** Matches a file against an `<input accept>` value: extensions, exact MIME types, and `type/*`. */
export function matchesAccept(file: File, accept: string | undefined) {
  const rules = (accept ?? '')
    .split(',')
    .map((rule) => rule.trim().toLowerCase())
    .filter(Boolean)
  if (!rules.length) return true
  const name = file.name.toLowerCase()
  const type = file.type.toLowerCase().split(';')[0]!.trim()
  return rules.some((rule) => {
    if (rule === '*' || rule === '*/*') return true
    if (rule.startsWith('.')) return name.endsWith(rule)
    if (rule.endsWith('/*')) return type.startsWith(rule.slice(0, -1))
    return type === rule
  })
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
export async function expandDataTransferItems(items: DataTransferItemList) {
  const sources = Array.from(items)
    .filter((item) => item.kind === 'file')
    .map((item) => item.webkitGetAsEntry?.() ?? item.getAsFile())
  const files = await Promise.all(
    sources.map((source) => {
      if (!source) return []
      if (source instanceof File) return [source]
      return readEntry(source)
    }),
  )
  return files.flat()
}
