'use client'
import type { FC } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { RiDownloadLine } from '@remixicon/react'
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
        <RiDownloadLine aria-hidden="true" className="size-4" />
      </IconButton>
    )
  }

  return (
    <Button onClick={handleDownload}>
      <RiDownloadLine className="size-4" />
      <span>{t(($) => $['operation.download'], { ns: 'common' })}</span>
    </Button>
  )
}
export default React.memo(ResDownload)
