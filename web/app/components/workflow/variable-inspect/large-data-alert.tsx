'use client'
import type { FC } from 'react'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'

type Props = Readonly<{
  textHasNoExport?: boolean
  downloadUrl?: string
  className?: string
}>

const LargeDataAlert: FC<Props> = ({ textHasNoExport, downloadUrl, className }) => {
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
export default React.memo(LargeDataAlert)
