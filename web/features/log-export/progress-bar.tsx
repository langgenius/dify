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
  indeterminateText,
  className,
}: {
  percentage?: number
  rows?: string
  indeterminateText?: string
  className?: string
}) {
  const { t } = useTranslation(['appLog'])
  const locale = useLocale()
  const fallbackText = indeterminateText ?? t(($) => $['export.progressPreparing'])
  return (
    <Progress
      value={percentage ?? null}
      locale={locale}
      getAriaValueText={(formattedValue, value) =>
        rows ?? (value === null ? fallbackText : formattedValue)
      }
      className={className}
    >
      <ProgressLabel className="sr-only">{t(($) => $['export.title'])}</ProgressLabel>
      <ProgressTrack className="h-1.5 rounded-full bg-components-progress-brand-bg">
        <ProgressIndicator className="rounded-full bg-components-progress-brand-progress" />
      </ProgressTrack>
    </Progress>
  )
}
