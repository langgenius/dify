import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerGroup,
  DateTimePickerIcon,
  DateTimePickerLabel,
  DateTimePickerTrigger,
  DateTimePickerValue,
} from '@/app/components/base/date-time-picker/date-time-picker'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import useTimestamp from '@/hooks/use-timestamp'

type Props = Readonly<{
  className?: string
  label?: string
  value?: number | null
  readOnly?: boolean
  onChange: (date: number | null) => void
}>
function WrappedDatePicker({ className, label, value, readOnly, onChange }: Props) {
  const { t } = useTranslation(['common', 'dataset', 'datasetDocuments'])
  const { data: timezone = 'UTC' } = useQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.timezone || 'UTC',
  })
  const { formatTime } = useTimestamp()
  const placeholder = t(($) => $['metadata.chooseTime'], { ns: 'dataset' })
  return (
    <DateTimePicker
      readOnly={readOnly}
      placeholder={placeholder}
      value={value == null ? null : new Date(value * 1000)}
      timeZone={timezone}
      onValueChange={(next) => onChange(next ? Math.floor(next.getTime() / 1000) : null)}
    >
      <DateTimePickerLabel className="sr-only">{label || placeholder}</DateTimePickerLabel>
      <DateTimePickerGroup className={cn('w-full', className)}>
        <DateTimePickerTrigger className="h-6 rounded-md ps-1.5 text-xs">
          <DateTimePickerValue className="min-w-0 flex-1 truncate">
            {value == null
              ? placeholder
              : formatTime(
                  value,
                  t(($) => $['metadata.dateTimeFormat'], { ns: 'datasetDocuments' }),
                )}
          </DateTimePickerValue>
          <DateTimePickerIcon />
        </DateTimePickerTrigger>
        <DateTimePickerClear aria-label={t(($) => $['operation.clear'], { ns: 'common' })} />
      </DateTimePickerGroup>
      <DateTimePickerContent />
    </DateTimePicker>
  )
}
export default WrappedDatePicker
