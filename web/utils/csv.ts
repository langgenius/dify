import { jsonToCSV } from 'react-papaparse'
import { downloadBlob } from './download'

type CsvData = Parameters<typeof jsonToCSV>[0]
type CsvConfig = Parameters<typeof jsonToCSV>[1]

export function downloadCsv({
  data,
  fileName,
  bom = true,
  config,
}: {
  data: CsvData
  fileName: string
  bom?: boolean
  config?: CsvConfig
}) {
  const content = jsonToCSV(data, config)
  const file = new Blob([`${bom ? '\uFEFF' : ''}${content}`], {
    type: 'text/csv;charset=utf-8;',
  })
  downloadBlob({
    data: file,
    fileName: fileName.endsWith('.csv') ? fileName : `${fileName}.csv`,
  })
}
