'use client'
import type { FC } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { downloadCsv } from '@/utils/csv'

type IResDownloadProps = {
  compact: boolean
  values: Record<string, string>[]
}

const ResDownload: FC<IResDownloadProps> = ({ compact, values }) => {
  const { t } = useTranslation(['common'])

  const handleDownload = () => {
    downloadCsv({ data: values, fileName: 'result' })
  }

  if (compact) {
    return (
      <IconButton
        aria-label={t(($) => $['operation.download'], { ns: 'common' })}
        onClick={handleDownload}
      >
        <span aria-hidden="true" className="i-ri-download-line size-4" />
      </IconButton>
    )
  }

  return (
    <Button onClick={handleDownload}>
      <span aria-hidden="true" className="i-ri-download-line size-4" />
      <span>{t(($) => $['operation.download'], { ns: 'common' })}</span>
    </Button>
  )
}
export default React.memo(ResDownload)
