import { expandDataTransferItems, matchesAccept } from '../utils'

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
    ['archive.tar.gz', '', '.gz', true],
    ['photo.png', 'image/png', 'image/*', true],
    ['notes.txt', 'text/plain;charset=utf-8', 'text/plain', true],
    ['anything.bin', '', '*/*', true],
    ['anything.bin', '', '', true],
    ['photo.png', 'image/png', '.csv, text/csv', false],
  ])('%s (%s) against "%s" is %s', (name, type, accept, expected) => {
    expect(matchesAccept(file(name, type), accept)).toBe(expected)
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
})
