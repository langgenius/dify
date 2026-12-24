import { captureDownloads } from '@/test/download'
import { downloadCsv } from './csv'

afterEach(() => vi.restoreAllMocks())

it('exports CSV data with UTF-8 BOM and appends the .csv extension when omitted', async () => {
  const downloads = captureDownloads()

  downloadCsv({
    data: [{ name: 'Alice', note: 'Hello, "world"' }],
    fileName: 'report',
  })

  expect(downloads).toHaveLength(1)
  expect(downloads[0]!.filename).toBe('report.csv')
  expect(downloads[0]!.blob.type).toBe('text/csv;charset=utf-8;')
  expect(await downloads[0]!.blob.text()).toBe('\uFEFFname,note\r\nAlice,"Hello, ""world"""')
})

it('preserves an existing .csv suffix and omits BOM when disabled', async () => {
  const downloads = captureDownloads()

  downloadCsv({
    data: [['col'], ['val']],
    fileName: 'already-named.csv',
    bom: false,
  })

  expect(downloads).toHaveLength(1)
  expect(downloads[0]!.filename).toBe('already-named.csv')
  expect(await downloads[0]!.blob.text()).toBe('col\r\nval')
})
