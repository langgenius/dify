'use client'

import type { LogCustomDateRange } from './log-time-range'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import Chip from '@/app/components/base/chip'
import {
  DatePicker,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
  DatePickerValue,
} from '@/app/components/base/date-time-picker/date-picker'
import { formatToLocalTime } from '@/utils/format'
import { logDayjs } from './log-time-range'

type LogTimeSelection<T extends string> = { period: T | 'custom'; customRange?: LogCustomDateRange }

type LogTimeRangePickerProps<T extends string> = {
  value: LogTimeSelection<T>
  options: { value: T; label: string }[]
  onChange: (value: LogTimeSelection<T>) => void
  timezone: string
  disabled?: boolean
  allowCustom?: boolean
} & ({ variant: 'field'; clearedPeriod?: never } | { variant: 'toolbar'; clearedPeriod: T })

export function LogTimeRangePicker<T extends string>({
  variant,
  value,
  options,
  onChange,
  timezone,
  disabled = false,
  clearedPeriod,
  allowCustom = true,
}: LogTimeRangePickerProps<T>) {
  const { t } = useTranslation(['appLog', 'time'])
  const locale = useLocale()
  const isField = variant === 'field'
  const label = t(($) => $['export.timeRange'], { ns: 'appLog' })
  const items = allowCustom
    ? [
        ...options,
        { value: 'custom' as const, label: t(($) => $['filter.period.custom'], { ns: 'appLog' }) },
      ]
    : options
  const today = logDayjs().tz(timezone)
  const todayDate = today.format('YYYY-MM-DD')
  const range = allowCustom && value.period === 'custom' ? value.customRange : undefined
  const dateFieldClassName = isField ? 'flex min-w-0 flex-col gap-2' : 'contents'
  const dateLabelClassName = isField ? 'system-xs-regular text-text-tertiary' : 'sr-only'
  const dateTriggerClassName = isField
    ? 'w-full justify-start gap-1.5 px-2'
    : 'h-8 w-auto gap-1 px-2'
  const dateIcon = isField && (
    <span
      aria-hidden="true"
      className="i-ri-calendar-line size-4 shrink-0 text-text-tertiary forced-colors:text-[ButtonText] forced-colors:forced-color-adjust-none"
    />
  )

  function dateLabel(dateValue: string) {
    if (isField) {
      return new Intl.DateTimeFormat(locale, {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        calendar: 'gregory',
        timeZone: 'UTC',
      }).format(new Date(dateValue))
    }
    const date = logDayjs(dateValue)
    return formatToLocalTime(date, locale, date.year() === today.year() ? 'MMM D' : 'MMM D, YYYY')
  }

  function selectPeriod(period: T | 'custom') {
    if (period !== 'custom') {
      onChange({ period, customRange: undefined })
      return
    }
    onChange({
      period,
      customRange: range ?? {
        start: today.subtract(7, 'day').format('YYYY-MM-DD'),
        end: todayDate,
      },
    })
  }

  return (
    <div className={isField ? 'space-y-2' : 'flex flex-wrap items-center gap-2'}>
      {isField ? (
        <Select<T | 'custom'>
          value={value.period}
          items={items}
          onValueChange={(next) => next && selectPeriod(next)}
          disabled={disabled}
        >
          <div className="flex flex-col gap-1.5">
            <SelectLabel>{label}</SelectLabel>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
          </div>
          <SelectContent>
            {items.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                <SelectItemText>{option.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <Chip
          className={range ? undefined : 'min-w-37.5'}
          panelClassName="w-67.5 [&>[role=listbox]]:max-h-none"
          leftIcon={<span className="i-ri-calendar-line size-4 text-text-secondary" aria-hidden />}
          value={value.period}
          items={items.map(({ value: itemValue, label: itemLabel }) => ({
            value: itemValue,
            name: itemLabel,
          }))}
          onSelect={({ value: nextPeriod }) => selectPeriod(nextPeriod)}
          onClear={() => selectPeriod(clearedPeriod)}
          disabled={disabled}
        />
      )}
      {range && (
        <div
          className={isField ? 'grid min-w-0 grid-cols-2 gap-2' : 'flex min-w-0 items-center gap-2'}
        >
          <DatePicker
            value={range.start}
            maxDate={range.end}
            disabled={disabled}
            onValueChange={(start) =>
              start && onChange({ period: 'custom', customRange: { ...range, start } })
            }
          >
            <div className={dateFieldClassName}>
              <DatePickerLabel className={dateLabelClassName}>
                {t(($) => $[isField ? 'picker.from' : 'picker.startDate'], { ns: 'time' })}
              </DatePickerLabel>
              <DatePickerTrigger className={dateTriggerClassName}>
                {dateIcon}
                <DatePickerValue className="min-w-0 truncate">
                  {dateLabel(range.start)}
                </DatePickerValue>
              </DatePickerTrigger>
            </div>
            <DatePickerContent />
          </DatePicker>
          {!isField && (
            <span aria-hidden="true" className="text-text-tertiary">
              –
            </span>
          )}
          <DatePicker
            value={range.end}
            minDate={range.start}
            maxDate={todayDate}
            disabled={disabled}
            onValueChange={(end) =>
              end && onChange({ period: 'custom', customRange: { ...range, end } })
            }
          >
            <div className={dateFieldClassName}>
              <DatePickerLabel className={dateLabelClassName}>
                {t(($) => $[isField ? 'picker.to' : 'picker.endDate'], { ns: 'time' })}
              </DatePickerLabel>
              <DatePickerTrigger className={dateTriggerClassName}>
                {dateIcon}
                <DatePickerValue className="min-w-0 truncate">
                  {dateLabel(range.end)}
                </DatePickerValue>
              </DatePickerTrigger>
            </div>
            <DatePickerContent />
          </DatePicker>
        </div>
      )}
    </div>
  )
}
