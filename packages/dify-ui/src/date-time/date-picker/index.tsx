'use client'

import type { CalendarPanelLabels, CalendarPanelProps } from '../internal/calendar-panel'
import type {
  PickerClearProps,
  PickerContentProps,
  PickerFieldProps,
  PickerGroupProps,
  PickerIconProps,
  PickerLabelProps,
  PickerTriggerProps,
  PickerValueProps,
} from '../internal/picker-parts'
import type {
  PickerChangeEventDetails,
  PickerChangeEventReason,
} from '../internal/use-picker-value'
import { createChangeEventDetails } from '@base-ui/react/internals/createBaseUIEventDetails'
import { useStableCallback } from '@base-ui/utils/useStableCallback'
import { enUS } from '@daypicker/react/locale/en-US'
import * as React from 'react'
import { CalendarPanel } from '../internal/calendar-panel'
import { formatDateValue, getInitialMonth, requireDateValue } from '../internal/date-value'
import {
  PickerClear,
  PickerContent,
  PickerGroup,
  PickerIcon,
  PickerLabel,
  PickerRoot,
  PickerTrigger,
  PickerValue,
  usePickerContext,
} from '../internal/picker-parts'
import { usePickerValue } from '../internal/use-picker-value'

type DatePickerLabels = CalendarPanelLabels & { close: string }

type DatePickerChangeEventReason = PickerChangeEventReason
type DatePickerChangeEventDetails = PickerChangeEventDetails

type DatePickerProps = PickerFieldProps &
  Pick<CalendarPanelProps, 'locale' | 'minDate' | 'maxDate' | 'isDateUnavailable'> & {
    /**
     * The controlled value, a Gregorian `YYYY-MM-DD` civil date; `null` represents an empty field.
     *
     * To render an uncontrolled date picker, use the `defaultValue` prop instead.
     */
    value?: string | null
    /**
     * The uncontrolled value when the picker is initially rendered.
     *
     * To render a controlled date picker, use the `value` prop instead.
     * @default null
     */
    defaultValue?: string | null
    /** Called on day confirmation, clearing or form reset. */
    onValueChange?: (value: string | null, details: DatePickerChangeEventDetails) => void
    /**
     * Text for the built-in controls and messages, usually translated strings.
     * Missing entries fall back to English.
     */
    labels?: Partial<DatePickerLabels>
  }
type ContextValue = Pick<
  DatePickerProps,
  'locale' | 'minDate' | 'maxDate' | 'isDateUnavailable'
> & {
  labels: DatePickerLabels
  value: Exclude<DatePickerProps['value'], undefined>
  commit: (value: string | null, details: DatePickerChangeEventDetails) => boolean
}
const Context = React.createContext<ContextValue | null>(null)
function useDatePickerContext() {
  const context = React.use(Context)
  if (!context) throw new Error('DatePicker parts require DatePicker.')
  return context
}
const defaultLabels: DatePickerLabels = {
  previousMonth: 'Previous month',
  nextMonth: 'Next month',
  chooseMonthAndYear: 'Choose month and year',
  month: 'Month',
  year: 'Year',
  cancel: 'Cancel',
  close: 'Close',
  apply: 'OK',
  unavailable: 'This date is unavailable.',
}

/**
 * Groups all parts of a calendar date picker storing a Gregorian `YYYY-MM-DD` value.
 * Doesn't render its own HTML element.
 *
 * Commits changes on day selection, clearing, or form reset; integrates with `Field` and native
 * form validation.
 */
function DatePicker({
  value: valueProp,
  defaultValue = null,
  onValueChange,
  labels: labelsProp,
  locale,
  minDate,
  maxDate,
  isDateUnavailable,
  children,
  ...props
}: DatePickerProps) {
  const { value, commit: commitValue } = usePickerValue<string>({
    value: valueProp,
    defaultValue,
    onValueChange,
    disabled: props.disabled,
    readOnly: props.readOnly,
    name: 'DatePicker',
  })
  const parsedValue = requireDateValue(value)
  if (minDate) requireDateValue(minDate)
  if (maxDate) requireDateValue(maxDate)
  if (minDate && maxDate && minDate > maxDate) throw new RangeError('minDate exceeds maxDate')
  const unavailable = Boolean(
    value &&
    ((minDate && value < minDate) || (maxDate && value > maxDate) || isDateUnavailable?.(value)),
  )

  const commit = useStableCallback(commitValue)
  const labels = React.useMemo(() => ({ ...defaultLabels, ...labelsProp }), [labelsProp])
  const context = React.useMemo<ContextValue>(
    () => ({ value, commit, labels, locale, minDate, maxDate, isDateUnavailable }),
    [commit, isDateUnavailable, labels, locale, maxDate, minDate, value],
  )

  return (
    <Context value={context}>
      <PickerRoot
        {...props}
        invalid={props.invalid || unavailable}
        validationMessage={unavailable ? labels.unavailable : props.validationMessage}
        placeholder={props.placeholder ?? 'Select date'}
        displayValue={
          parsedValue
            ? new Intl.DateTimeFormat(locale?.code ?? 'en-US', {
                year: 'numeric',
                calendar: 'gregory',
                month: 'short',
                day: 'numeric',
                timeZone: 'UTC',
              }).format(parsedValue)
            : ''
        }
        value={value}
        serializedValue={value ?? ''}
        onClear={(details) => commit(null, details)}
        onReset={(details) => commit(defaultValue, details)}
      >
        {children}
      </PickerRoot>
    </Context>
  )
}
type DatePickerTriggerProps = PickerTriggerProps
type DatePickerContentProps = PickerContentProps
type DatePickerClearProps = PickerClearProps
type DatePickerLabelProps = PickerLabelProps
type DatePickerValueProps = PickerValueProps
const DatePickerTrigger = PickerTrigger
const DatePickerClear = PickerClear
type DatePickerGroupProps = PickerGroupProps
type DatePickerIconProps = PickerIconProps
const DatePickerGroup = PickerGroup
/**
 * The decorative trailing icon of a custom Trigger, hidden while Clear takes its place.
 * Renders a `<span>` element.
 */
function DatePickerIcon(props: DatePickerIconProps) {
  return <PickerIcon {...props} glyph="i-dify-ui-ri-calendar-line" />
}
const DatePickerLabel = PickerLabel
const DatePickerValue = PickerValue
function DatePickerContent(props: DatePickerContentProps) {
  const { value, labels } = useDatePickerContext()
  return (
    <PickerContent {...props} closeLabel={labels.close}>
      <Session key={value ?? ''} />
    </PickerContent>
  )
}
function Session() {
  const {
    value,
    commit,
    locale = enUS,
    minDate,
    maxDate,
    isDateUnavailable,
    labels,
  } = useDatePickerContext()
  const { close, canEdit, readOnly } = usePickerContext()
  const [displayMonth, setDisplayMonth] = React.useState(() =>
    getInitialMonth(value ?? formatDateValue(new Date()), minDate, maxDate),
  )
  return (
    <CalendarPanel
      value={value}
      onSelect={(next, event) => {
        if (
          canEdit() &&
          commit(
            next,
            createChangeEventDetails('item-press', event.nativeEvent, event.currentTarget),
          )
        )
          close()
      }}
      displayMonth={displayMonth}
      onDisplayMonthChange={setDisplayMonth}
      locale={locale}
      minDate={minDate}
      maxDate={maxDate}
      isDateUnavailable={isDateUnavailable}
      labels={labels}
      readOnly={readOnly}
    />
  )
}

export {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerGroup,
  DatePickerIcon,
  DatePickerLabel,
  DatePickerTrigger,
  DatePickerValue,
}
export type {
  DatePickerChangeEventDetails,
  DatePickerChangeEventReason,
  DatePickerClearProps,
  DatePickerContentProps,
  DatePickerGroupProps,
  DatePickerIconProps,
  DatePickerLabelProps,
  DatePickerProps,
  DatePickerTriggerProps,
  DatePickerValueProps,
}
