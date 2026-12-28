import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
} from '@langgenius/dify-ui/progress'
import { useLocale } from '#i18n'

export function LogProgressBar({
  label,
  percentage,
  rows,
  indeterminateText,
  className,
}: {
  label: string
  percentage?: number
  rows?: string
  indeterminateText?: string
  className?: string
}) {
  const locale = useLocale()
  return (
    <Progress
      value={percentage ?? null}
      locale={locale}
      getAriaValueText={(formattedValue, value) =>
        rows ?? (value === null ? (indeterminateText ?? label) : formattedValue)
      }
      className={className}
    >
      <ProgressLabel className="sr-only">{label}</ProgressLabel>
      <ProgressTrack className="h-1.5 rounded-full bg-components-progress-brand-bg">
        <ProgressIndicator className="rounded-full bg-components-progress-brand-progress" />
      </ProgressTrack>
    </Progress>
  )
}
