'use client'
import type { FC } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import CSVDownload from './csv-download'
import CSVReader from './csv-reader'

type IRunBatchProps = {
  vars: { name: string }[]
  onSend: (data: string[][]) => void
  disabled?: boolean
  isAllFinished: boolean
}

const RunBatch: FC<IRunBatchProps> = ({ vars, onSend, isAllFinished, disabled = false }) => {
  const { t } = useTranslation(['share'])

  const [csvData, setCsvData] = React.useState<string[][]>([])
  const [isParsed, setIsParsed] = React.useState(false)
  const handleParsed = (data: string[][]) => {
    setCsvData(data)
    // console.log(data)
    setIsParsed(true)
  }

  const handleSend = () => {
    if (!disabled) onSend(csvData)
  }
  return (
    <div className="pt-4">
      <CSVReader onParsed={handleParsed} />
      <CSVDownload vars={vars} />
      <div className="flex justify-end">
        <Button
          variant="primary"
          className="mt-4 ps-3 pe-4 max-md:grow"
          onClick={handleSend}
          disabled={disabled || !isParsed || !isAllFinished}
        >
          <span
            aria-hidden="true"
            className={cn(
              'size-4 shrink-0',
              isAllFinished
                ? 'i-ri-play-large-line'
                : 'i-ri-loader-2-line animate-spin motion-reduce:animate-none',
            )}
          />
          <span className="text-[13px] uppercase">
            {t(($) => $['generation.run'], { ns: 'share' })}
          </span>
        </Button>
      </div>
    </div>
  )
}
export default React.memo(RunBatch)
