import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
} from '@langgenius/dify-ui/progress'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'

export function LogExportProgressBar({
  percentage,
  rows,
  className,
}: {
  percentage?: number
  rows?: string
  className?: string
}) {
  const { t } = useTranslation(['appLog'])
  const locale = useLocale()
  return (
    <Progress
      value={percentage ?? null}
      locale={locale}
      getAriaValueText={rows ? () => rows : undefined}
      className={className}
    >
      <ProgressLabel className="sr-only">{t(($) => $['export.title'])}</ProgressLabel>
      <ProgressTrack className="h-1.5 rounded-full bg-components-progress-brand-bg">
        <ProgressIndicator className="rounded-full bg-components-progress-brand-progress" />
      </ProgressTrack>
    </Progress>
  )
}
