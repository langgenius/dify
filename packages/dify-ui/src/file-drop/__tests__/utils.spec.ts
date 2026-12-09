import { expandDataTransferItems, extractDroppedFiles, matchesAccept } from '../utils'

const file = (name: string, type = '') => new File(['x'], name, { type })

function fileEntry(item: File, failing = false) {
  return {
    isFile: true,
    isDirectory: false,
    name: item.name,
    file: (resolve: (file: File) => void, reject: (error: Error) => void) =>
      failing ? reject(new Error('unreadable')) : resolve(item),
  }
}

function directoryEntry(name: string, batches: unknown[][]) {
  return {
    isFile: false,
    isDirectory: true,
    name,
    createReader: () => {
      const pending = [...batches, []]
      return { readEntries: (resolve: (entries: unknown[]) => void) => resolve(pending.shift()!) }
    },
  }
}

function itemList(entries: unknown[]) {
  return entries.map((entry) => ({
    kind: 'file',
    webkitGetAsEntry: () => entry,
    getAsFile: () => null,
  })) as unknown as DataTransferItemList
}

describe('matchesAccept', () => {
  it.each([
    ['report.PDF', '', '.pdf', true],
    ['report.pdf', '', '.PDF', true],
    ['report.pdf.exe', '', '.pdf', false],
    ['archive.tar.gz', '', '.gz', true],
    ['photo.png', 'image/png', 'image/*', true],
    ['photo.png', 'images/png', 'image/*', false],
    ['notes.txt', 'text/plain;charset=utf-8', 'text/plain', true],
    ['data.csv', 'text/csv;charset=utf-8', 'text/csv;charset=utf-8', true],
    ['export', 'text/csv', '.csv, text/csv', true],
    ['anything.bin', '', '*/*', true],
    ['anything.bin', '', '', true],
    ['anything.bin', '', ' , ', true],
    ['anything.bin', '', undefined, true],
    ['photo.png', 'image/png', '.csv, text/csv', false],
  ])('%s (%s) against %o is %s', (name, type, accept, expected) => {
    expect(matchesAccept(file(name, type), accept)).toBe(expected)
  })
})

describe('extractDroppedFiles', () => {
  it('skips dropped directories while keeping loose files', () => {
    const loose = file('readme.md', 'text/markdown')
    const dataTransfer = {
      files: [file('docs'), loose],
      items: [
        {
          kind: 'file',
          webkitGetAsEntry: () => directoryEntry('docs', []),
          getAsFile: () => file('docs'),
        },
        {
          kind: 'file',
          webkitGetAsEntry: () => fileEntry(loose),
          getAsFile: () => loose,
        },
      ],
    } as unknown as DataTransfer

    expect(extractDroppedFiles(dataTransfer)).toEqual([loose])
  })

  it('returns an empty list when only directories are dropped', () => {
    const dataTransfer = {
      files: [file('docs')],
      items: [
        {
          kind: 'file',
          webkitGetAsEntry: () => directoryEntry('docs', []),
          getAsFile: () => file('docs'),
        },
      ],
    } as unknown as DataTransfer

    expect(extractDroppedFiles(dataTransfer)).toEqual([])
  })

  it('falls back to dataTransfer.files when items or webkitGetAsEntry are unavailable', () => {
    const loose = file('data.csv', 'text/csv')
    expect(extractDroppedFiles({ files: [loose] } as unknown as DataTransfer)).toEqual([loose])
    expect(
      extractDroppedFiles({
        files: [loose],
        items: [{ kind: 'file' }],
      } as unknown as DataTransfer),
    ).toEqual([loose])
  })
})

describe('expandDataTransferItems', () => {
  it('reads every batch of nested folders and keeps loose files', async () => {
    const files = ['a.md', 'b.md', 'c.md', 'd.md'].map((name) => file(name))
    const nested = directoryEntry('nested', [[fileEntry(files[2]!)]])
    const folder = directoryEntry('docs', [[fileEntry(files[0]!), nested], [fileEntry(files[1]!)]])

    const result = await expandDataTransferItems(itemList([folder, fileEntry(files[3]!)]))

    expect(result).toEqual(expect.arrayContaining(files))
    expect(result).toHaveLength(4)
  })

  it('skips entries that cannot be read', async () => {
    const readable = file('ok.md')
    const folder = directoryEntry('docs', [
      [fileEntry(readable), fileEntry(file('locked.md'), true)],
    ])

    await expect(expandDataTransferItems(itemList([folder]))).resolves.toEqual([readable])
  })

  it('keeps entries read before a directory reader error and handles empty folders', async () => {
    const readable = file('ok.md')
    let called = false
    const failingFolder = {
      isFile: false,
      isDirectory: true,
      name: 'docs',
      createReader: () => ({
        readEntries: (resolve: (entries: unknown[]) => void, reject: (error: Error) => void) => {
          if (!called) {
            called = true
            resolve([fileEntry(readable)])
          } else {
            reject(new Error('read failed'))
          }
        },
      }),
    }
    const emptyFolder = directoryEntry('empty', [])

    await expect(expandDataTransferItems(itemList([failingFolder, emptyFolder]))).resolves.toEqual([
      readable,
    ])
  })

  it('ignores non-file items and falls back to getAsFile when webkitGetAsEntry returns null', async () => {
    const fallback = file('plain.txt', 'text/plain')
    const items = [
      { kind: 'string', webkitGetAsEntry: () => null, getAsFile: () => null },
      { kind: 'file', webkitGetAsEntry: () => null, getAsFile: () => fallback },
      { kind: 'file', webkitGetAsEntry: () => null, getAsFile: () => null },
    ] as unknown as DataTransferItemList

    await expect(expandDataTransferItems(items)).resolves.toEqual([fallback])
  })
})
