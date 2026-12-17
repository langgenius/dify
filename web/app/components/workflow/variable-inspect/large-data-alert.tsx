'use client'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'

type Props = {
  textHasNoExport?: boolean
  downloadUrl?: string
  className?: string
}

const LargeDataAlert = ({ textHasNoExport, downloadUrl, className }: Props) => {
  const { t } = useTranslation(['workflowDebug'])
  return (
    <Alert type="info" className={className}>
      <AlertTitle>
        {textHasNoExport
          ? t(($) => $['debug.variableInspect.largeDataNoExport'], { ns: 'workflowDebug' })
          : t(($) => $['debug.variableInspect.largeData'], { ns: 'workflowDebug' })}
      </AlertTitle>
      {downloadUrl && (
        <TextLink
          href={downloadUrl}
          target="_blank"
          className="self-start system-xs-medium-uppercase"
        >
          {t(($) => $['debug.variableInspect.export'], { ns: 'workflowDebug' })}
        </TextLink>
      )}
    </Alert>
  )
}
export default memo(LargeDataAlert)
