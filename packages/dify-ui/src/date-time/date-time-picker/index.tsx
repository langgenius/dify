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
import type { TimePanelLabels, TimePanelProps } from '../internal/time-panel'
import type {
  PickerChangeEventDetails,
  PickerChangeEventReason,
} from '../internal/use-picker-value'
import type { ZonedWallTime } from './zoned-value'
import { createChangeEventDetails } from '@base-ui/react/internals/createBaseUIEventDetails'
import { useValueChanged } from '@base-ui/react/internals/useValueChanged'
import { useStableCallback } from '@base-ui/utils/useStableCallback'
import { enUS } from '@daypicker/react/locale/en-US'
import * as React from 'react'
import { Button } from '../../button'
import { CalendarPanel } from '../internal/calendar-panel'
import { getInitialMonth, requireDateValue } from '../internal/date-value'
import { PickerPanel, PickerPanelHeader } from '../internal/picker-panel'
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
import { TimePanel } from '../internal/time-panel'
import { usePickerValue } from '../internal/use-picker-value'
import { getZonedWallTime, resolveZonedWallTime } from './zoned-value'

type DateTimePickerLabels = CalendarPanelLabels &
  TimePanelLabels & { close: string; pickTime: string; backToDate: string; now: string }
type DateTimePickerChangeEventReason = PickerChangeEventReason
type DateTimePickerChangeEventDetails = PickerChangeEventDetails

type DateTimePickerProps = PickerFieldProps &
  Pick<CalendarPanelProps, 'locale' | 'minDate' | 'maxDate' | 'isDateUnavailable'> &
  Pick<TimePanelProps, 'hourCycle'> & {
    /**
     * The controlled value, an instant displayed in `timeZone`; `null` represents an empty field.
     *
     * To render an uncontrolled date-time picker, use the `defaultValue` prop instead.
     */
    value?: Date | null
    /**
     * The uncontrolled value when the picker is initially rendered.
     *
     * To render a controlled date-time picker, use the `value` prop instead.
     * @default null
     */
    defaultValue?: Date | null
    /** Called on OK, clearing or form reset; popup draft edits do not emit changes. */
    onValueChange?: (value: Date | null, details: DateTimePickerChangeEventDetails) => void
    /**
     * The IANA time zone used to display and edit the value, such as `'Asia/Shanghai'`.
     */
    timeZone: string
    /**
     * Returns `true` for a wall-clock time in `timeZone` that cannot be selected.
     */
    isTimeUnavailable?: (wall: Readonly<ZonedWallTime>) => boolean
    /**
     * Text for the built-in controls and messages, usually translated strings.
     * Missing entries fall back to English.
     */
    labels?: Partial<DateTimePickerLabels>
  }
type ContextValue = Pick<
  DateTimePickerProps,
  | 'timeZone'
  | 'locale'
  | 'minDate'
  | 'maxDate'
  | 'isDateUnavailable'
  | 'isTimeUnavailable'
  | 'hourCycle'
> & {
  labels: DateTimePickerLabels
  value: Exclude<DateTimePickerProps['value'], undefined>
  commit: (value: Date | null, details: DateTimePickerChangeEventDetails) => boolean
}
const Context = React.createContext<ContextValue | null>(null)
function useDateTimePickerContext() {
  const context = React.use(Context)
  if (!context) throw new Error('DateTimePicker parts require DateTimePicker.')
  return context
}
const defaultLabels: DateTimePickerLabels = {
  previousMonth: 'Previous month',
  nextMonth: 'Next month',
  chooseMonthAndYear: 'Choose month and year',
  month: 'Month',
  year: 'Year',
  cancel: 'Cancel',
  close: 'Close',
  apply: 'OK',
  hour: 'Hour',
  minute: 'Minute',
  period: 'Period',
  am: 'AM',
  pm: 'PM',
  pickTime: 'Pick Time',
  backToDate: 'Pick Date',
  now: 'Now',
  unavailable: 'This date or time is unavailable.',
}

/**
 * Groups all parts of a date-and-time picker storing a `Date` instant formatted in `timeZone`.
 * Doesn't render its own HTML element.
 *
 * Popup edits stay in a draft until confirmed with the apply button; also commits on clearing or
 * form reset.
 */
function DateTimePicker({
  value: valueProp,
  defaultValue = null,
  onValueChange,
  labels: labelsProp,
  timeZone,
  locale,
  minDate,
  maxDate,
  isDateUnavailable,
  isTimeUnavailable,
  hourCycle,
  children,
  ...props
}: DateTimePickerProps) {
  const { value, commit: commitValue } = usePickerValue<Date>({
    value: valueProp,
    defaultValue,
    onValueChange,
    disabled: props.disabled,
    readOnly: props.readOnly,
    name: 'DateTimePicker',
  })
  if (value && Number.isNaN(value.getTime())) throw new RangeError('Invalid DateTimePicker value')
  if (minDate) requireDateValue(minDate)
  if (maxDate) requireDateValue(maxDate)
  if (minDate && maxDate && minDate > maxDate) throw new RangeError('minDate exceeds maxDate')
  const wall = value ? getZonedWallTime(value, timeZone) : null
  const unavailable = Boolean(
    wall &&
    ((minDate && wall.date < minDate) ||
      (maxDate && wall.date > maxDate) ||
      isDateUnavailable?.(wall.date) ||
      isTimeUnavailable?.(wall)),
  )

  const commit = useStableCallback(commitValue)
  const labels = React.useMemo(() => ({ ...defaultLabels, ...labelsProp }), [labelsProp])
  const context = React.useMemo<ContextValue>(
    () => ({
      value,
      commit,
      labels,
      timeZone,
      locale,
      minDate,
      maxDate,
      isDateUnavailable,
      isTimeUnavailable,
      hourCycle,
    }),
    [
      commit,
      hourCycle,
      isDateUnavailable,
      isTimeUnavailable,
      labels,
      locale,
      maxDate,
      minDate,
      timeZone,
      value,
    ],
  )

  return (
    <Context value={context}>
      <PickerRoot
        {...props}
        invalid={props.invalid || unavailable}
        validationMessage={unavailable ? labels.unavailable : props.validationMessage}
        placeholder={props.placeholder ?? 'Select date and time'}
        displayValue={
          value
            ? new Intl.DateTimeFormat(locale?.code ?? 'en-US', {
                year: 'numeric',
                calendar: 'gregory',
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit',
                timeZone,
                hour12: hourCycle !== 24,
              }).format(value)
            : ''
        }
        value={value}
        serializedValue={value?.toISOString() ?? ''}
        onClear={(details) => commit(null, details)}
        onReset={(details) => commit(defaultValue, details)}
      >
        {children}
      </PickerRoot>
    </Context>
  )
}
type DateTimePickerTriggerProps = PickerTriggerProps
type DateTimePickerContentProps = PickerContentProps
type DateTimePickerClearProps = PickerClearProps
type DateTimePickerLabelProps = PickerLabelProps
type DateTimePickerValueProps = PickerValueProps
const DateTimePickerTrigger = PickerTrigger
const DateTimePickerClear = PickerClear
type DateTimePickerGroupProps = PickerGroupProps
type DateTimePickerIconProps = PickerIconProps
const DateTimePickerGroup = PickerGroup
/**
 * The decorative trailing icon of a custom Trigger, hidden while Clear takes its place.
 * Renders a `<span>` element.
 */
function DateTimePickerIcon(props: DateTimePickerIconProps) {
  return <PickerIcon {...props} glyph="i-dify-ui-ri-calendar-line" />
}
const DateTimePickerLabel = PickerLabel
const DateTimePickerValue = PickerValue
function DateTimePickerContent(props: DateTimePickerContentProps) {
  const { value, timeZone, labels } = useDateTimePickerContext()
  return (
    <PickerContent {...props} closeLabel={labels.close}>
      <Session key={`${value?.getTime() ?? ''}-${timeZone}`} />
    </PickerContent>
  )
}
function Session() {
  const {
    value,
    commit,
    timeZone,
    locale = enUS,
    minDate,
    maxDate,
    isDateUnavailable,
    isTimeUnavailable,
    labels,
    hourCycle,
  } = useDateTimePickerContext()
  const { close, canEdit, readOnly } = usePickerContext()
  const [draft, setDraft] = React.useState(() => getZonedWallTime(value ?? new Date(), timeZone))
  const [displayMonth, setDisplayMonth] = React.useState(() =>
    getInitialMonth(draft.date, minDate, maxDate),
  )
  const [view, setView] = React.useState<'date' | 'time'>('date')
  const ref = React.useRef<HTMLDivElement>(null)
  function availableInstant(candidate: typeof draft) {
    const instant = resolveZonedWallTime(candidate, timeZone, value)
    if (
      !instant ||
      (minDate && candidate.date < minDate) ||
      (maxDate && candidate.date > maxDate) ||
      isDateUnavailable?.(candidate.date) ||
      isTimeUnavailable?.(candidate)
    )
      return null
    return instant
  }
  const unavailable = !availableInstant(draft)
  const timeText = new Intl.DateTimeFormat(locale.code ?? 'en-US', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: hourCycle !== 24,
    timeZone: 'UTC',
  }).format(new Date(`2025-01-01T${draft.time}:00Z`))
  const [scrollRequest, requestScroll] = React.useReducer((value: number) => value + 1, 0)
  function setNow() {
    requestScroll()
    const next = getZonedWallTime(new Date(), timeZone)
    setDraft(next)
    setDisplayMonth(getInitialMonth(next.date, minDate, maxDate))
  }
  const errorId = React.useId()
  // PickerContent owns initial focus; this handles only internal view changes.
  useValueChanged(view, () => {
    const target =
      ref.current?.querySelector<HTMLElement>(
        '[role="grid"] button[tabindex="0"], [role="option"][aria-selected="true"]',
      ) ?? ref.current?.querySelector<HTMLElement>('button:not(:disabled)')
    target?.focus({ preventScroll: true })
    target?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' })
  })
  function changeView(next: 'date' | 'time') {
    ref.current?.closest<HTMLElement>('[role="dialog"]')?.focus({ preventScroll: true })
    setView(next)
  }
  const apply = (
    <Button
      variant="primary"
      className="min-w-16"
      size="sm"
      disabled={unavailable}
      aria-describedby={unavailable ? errorId : undefined}
      onClick={(event) => {
        const instant = availableInstant(draft)
        if (
          instant &&
          canEdit() &&
          commit(
            instant,
            createChangeEventDetails('item-press', event.nativeEvent, event.currentTarget),
          )
        )
          close()
      }}
    >
      {labels.apply}
    </Button>
  )
  return (
    <div ref={ref} className="flex min-h-0 flex-col overflow-hidden">
      {view === 'date' ? (
        <CalendarPanel
          value={draft.date}
          onSelect={(date) => {
            if (!readOnly) setDraft({ ...draft, date })
          }}
          displayMonth={displayMonth}
          onDisplayMonthChange={setDisplayMonth}
          locale={locale}
          timeZone={timeZone}
          minDate={minDate}
          maxDate={maxDate}
          isDateUnavailable={isDateUnavailable}
          labels={labels}
          readOnly={readOnly}
          footer={
            <React.Fragment>
              <Button
                size="sm"
                variant="secondary-accent"
                className="gap-1 px-1.5"
                aria-label={`${labels.pickTime}: ${timeText}`}
                onClick={() => changeView('time')}
              >
                <span
                  className="i-dify-ui-ri-time-line size-3 forced-colors:text-[ButtonText] forced-colors:forced-color-adjust-none"
                  aria-hidden="true"
                />
                {timeText}
              </Button>
              {!readOnly && (
                <div className="flex gap-1">
                  <Button size="sm" variant="ghost-accent" onClick={setNow}>
                    {labels.now}
                  </Button>
                  {apply}
                </div>
              )}
            </React.Fragment>
          }
        />
      ) : (
        <PickerPanel
          header={<PickerPanelHeader>{labels.pickTime}</PickerPanelHeader>}
          footer={
            <React.Fragment>
              <Button
                size="sm"
                variant="secondary-accent"
                className="gap-1 px-1.5"
                onClick={() => changeView('date')}
              >
                <span
                  aria-hidden="true"
                  className="i-dify-ui-ri-calendar-line size-3 forced-colors:text-[ButtonText] forced-colors:forced-color-adjust-none"
                />
                {labels.backToDate}
              </Button>
              {!readOnly && (
                <div className="flex gap-1">
                  <Button size="sm" variant="ghost-accent" onClick={setNow}>
                    {labels.now}
                  </Button>
                  {apply}
                </div>
              )}
            </React.Fragment>
          }
        >
          <TimePanel
            scrollRequest={scrollRequest}
            value={draft.time}
            onValueChange={(update) =>
              setDraft((previous) => ({ ...previous, time: update(previous.time) }))
            }
            labels={labels}
            locale={locale.code}
            hourCycle={hourCycle}
            readOnly={readOnly}
          />
        </PickerPanel>
      )}
      {unavailable && (
        <p
          id={errorId}
          role="status"
          className="shrink-0 px-2 system-xs-regular text-text-destructive"
        >
          {labels.unavailable}
        </p>
      )}
    </div>
  )
}

export {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerGroup,
  DateTimePickerIcon,
  DateTimePickerLabel,
  DateTimePickerTrigger,
  DateTimePickerValue,
}
export type {
  DateTimePickerChangeEventDetails,
  DateTimePickerChangeEventReason,
  DateTimePickerClearProps,
  DateTimePickerContentProps,
  DateTimePickerGroupProps,
  DateTimePickerIconProps,
  DateTimePickerLabelProps,
  DateTimePickerProps,
  DateTimePickerTriggerProps,
  DateTimePickerValueProps,
}
