import { memo, useId } from 'react'
import { useTranslation } from 'react-i18next'

type SummaryTextProps = {
  value?: string
  onChange?: (value: string) => void
  disabled?: boolean
}
const SummaryText = ({ value, onChange, disabled }: SummaryTextProps) => {
  const { t } = useTranslation(['datasetDocuments'])
  const labelId = useId()

  return (
    <div className="space-y-1">
      <div id={labelId} className="system-xs-medium-uppercase text-text-tertiary">
        {t(($) => $['segment.summary'], { ns: 'datasetDocuments' })}
      </div>
      <textarea
        aria-labelledby={labelId}
        className="field-sizing-content max-h-36 min-h-6 w-full resize-none appearance-none overflow-y-auto border-0 bg-transparent p-0 system-sm-regular leading-6 text-text-secondary caret-primary-600 outline-hidden -outline-offset-2 outline-state-accent-solid placeholder:text-components-input-text-placeholder focus:outline-2 focus:outline-solid disabled:cursor-not-allowed"
        placeholder={t(($) => $['segment.summaryPlaceholder'], { ns: 'datasetDocuments' })}
        rows={1}
        value={value ?? ''}
        onChange={(event) => onChange?.(event.target.value)}
        disabled={disabled}
      />
    </div>
  )
}

export default memo(SummaryText)
