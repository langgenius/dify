'use client'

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
import { createChangeEventDetails } from '@base-ui/react/internals/createBaseUIEventDetails'
import { useStableCallback } from '@base-ui/utils/useStableCallback'
import { TZDate } from '@date-fns/tz'
import * as React from 'react'
import { Button } from '../../button'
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
import { formatTimeValue, requireTimeValue } from '../internal/time-value'
import { usePickerValue } from '../internal/use-picker-value'

type TimePickerLabels = TimePanelLabels & {
  title: string
  close: string
  now: string
  apply: string
  unavailable: string
}
type TimePickerChangeEventReason = PickerChangeEventReason
type TimePickerChangeEventDetails = PickerChangeEventDetails

type TimePickerProps = PickerFieldProps &
  Pick<TimePanelProps, 'hourCycle' | 'minuteStep'> & {
    /**
     * The controlled value, a 24-hour `HH:mm` wall time independent of a date or time zone;
     * `null` represents an empty field.
     *
     * To render an uncontrolled time picker, use the `defaultValue` prop instead.
     */
    value?: string | null
    /**
     * The uncontrolled value when the picker is initially rendered.
     *
     * To render a controlled time picker, use the `value` prop instead.
     * @default null
     */
    defaultValue?: string | null
    /** Called on OK, clearing or form reset; popup draft edits do not emit changes. */
    onValueChange?: (value: string | null, details: TimePickerChangeEventDetails) => void
    /**
     * Returns `true` for an `HH:mm` time that cannot be selected.
     */
    isTimeUnavailable?: (value: string) => boolean
    /**
     * The locale used to format the displayed time.
     * @default 'en-US'
     */
    locale?: Intl.LocalesArgument
    /** IANA zone used for Now and the initial empty draft; it does not convert value. */
    timeZone?: string
    /**
     * Text for the built-in controls and messages, usually translated strings.
     * Missing entries fall back to English.
     */
    labels?: Partial<TimePickerLabels>
  }
type ContextValue = Pick<
  TimePickerProps,
  'isTimeUnavailable' | 'locale' | 'hourCycle' | 'timeZone' | 'minuteStep'
> & {
  labels: TimePickerLabels
  value: Exclude<TimePickerProps['value'], undefined>
  commit: (value: string | null, details: TimePickerChangeEventDetails) => boolean
}
const Context = React.createContext<ContextValue | null>(null)
function useTimePickerContext() {
  const context = React.use(Context)
  if (!context) throw new Error('TimePicker parts require TimePicker.')
  return context
}
const defaultLabels: TimePickerLabels = {
  title: 'Pick Time',
  close: 'Close',
  hour: 'Hour',
  minute: 'Minute',
  period: 'Period',
  am: 'AM',
  pm: 'PM',
  now: 'Now',
  unavailable: 'This date or time is unavailable.',
  apply: 'OK',
}

/**
 * Groups all parts of a wall-clock time picker storing a 24-hour `HH:mm` value.
 * Doesn't render its own HTML element.
 *
 * Popup edits stay in a draft until confirmed with the apply button; `timeZone` affects only the
 * "Now" shortcut and initial empty draft.
 */
function TimePicker({
  value: valueProp,
  defaultValue = null,
  onValueChange,
  labels: labelsProp,
  isTimeUnavailable,
  locale,
  hourCycle,
  timeZone,
  minuteStep,
  children,
  ...props
}: TimePickerProps) {
  const { value, commit: commitValue } = usePickerValue<string>({
    value: valueProp,
    defaultValue,
    onValueChange,
    disabled: props.disabled,
    readOnly: props.readOnly,
    name: 'TimePicker',
  })
  requireTimeValue(value)
  const unavailable = Boolean(
    value && (isTimeUnavailable?.(value) || Number(value.slice(3)) % (minuteStep ?? 1) !== 0),
  )

  const commit = useStableCallback(commitValue)
  const labels = React.useMemo(() => ({ ...defaultLabels, ...labelsProp }), [labelsProp])
  const context = React.useMemo<ContextValue>(
    () => ({ value, commit, labels, isTimeUnavailable, locale, hourCycle, timeZone, minuteStep }),
    [commit, hourCycle, isTimeUnavailable, labels, locale, minuteStep, timeZone, value],
  )

  return (
    <Context value={context}>
      <PickerRoot
        {...props}
        invalid={props.invalid || unavailable}
        validationMessage={unavailable ? labels.unavailable : props.validationMessage}
        placeholder={props.placeholder ?? 'Select time'}
        displayValue={
          value
            ? new Intl.DateTimeFormat(locale ?? 'en-US', {
                hour: 'numeric',
                minute: '2-digit',
                hour12: hourCycle !== 24,
                timeZone: 'UTC',
              }).format(new Date(`2025-01-01T${value}:00Z`))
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
type TimePickerTriggerProps = PickerTriggerProps
type TimePickerContentProps = PickerContentProps
type TimePickerClearProps = PickerClearProps
type TimePickerLabelProps = PickerLabelProps
type TimePickerValueProps = PickerValueProps
function TimePickerTrigger(props: TimePickerTriggerProps) {
  return <PickerTrigger {...props} glyph="i-dify-ui-ri-time-line" />
}
const TimePickerClear = PickerClear
type TimePickerGroupProps = PickerGroupProps
type TimePickerIconProps = PickerIconProps
const TimePickerGroup = PickerGroup
/**
 * The decorative trailing icon of a custom Trigger, hidden while Clear takes its place.
 * Renders a `<span>` element.
 */
function TimePickerIcon(props: TimePickerIconProps) {
  return <PickerIcon {...props} glyph="i-dify-ui-ri-time-line" />
}
const TimePickerLabel = PickerLabel
const TimePickerValue = PickerValue
function TimePickerContent(props: TimePickerContentProps) {
  const { value, timeZone, labels } = useTimePickerContext()
  return (
    <PickerContent {...props} closeLabel={labels.close}>
      <Session key={`${value ?? ''}-${timeZone ?? ''}`} />
    </PickerContent>
  )
}
function currentTime(timeZone?: string, minuteStep = 1) {
  const now = timeZone ? new TZDate(Date.now(), timeZone) : new Date()
  return formatTimeValue({
    hour: now.getHours(),
    minute: Math.floor(now.getMinutes() / minuteStep) * minuteStep,
  })
}
function Session() {
  const {
    value,
    commit,
    isTimeUnavailable,
    labels,
    locale,
    hourCycle,
    timeZone,
    minuteStep = 1,
  } = useTimePickerContext()
  const { close, canEdit, readOnly } = usePickerContext()
  const [draft, setDraft] = React.useState(() => value ?? currentTime(timeZone, minuteStep))
  const unavailable = Boolean(
    isTimeUnavailable?.(draft) || Number(draft.slice(3)) % minuteStep !== 0,
  )
  const [scrollRequest, requestScroll] = React.useReducer((value: number) => value + 1, 0)
  const errorId = React.useId()
  return (
    <PickerPanel
      header={<PickerPanelHeader>{labels.title}</PickerPanelHeader>}
      message={
        unavailable && (
          <p id={errorId} role="status" className="px-2 system-xs-regular text-text-destructive">
            {labels.unavailable}
          </p>
        )
      }
      footer={
        !readOnly && (
          <React.Fragment>
            <Button
              size="sm"
              variant="ghost-accent"
              onClick={() => {
                setDraft(currentTime(timeZone, minuteStep))
                requestScroll()
              }}
            >
              {labels.now}
            </Button>
            <Button
              variant="primary"
              className="min-w-16"
              size="sm"
              disabled={unavailable}
              aria-describedby={unavailable ? errorId : undefined}
              onClick={(event) => {
                if (
                  canEdit() &&
                  commit(
                    draft,
                    createChangeEventDetails('item-press', event.nativeEvent, event.currentTarget),
                  )
                )
                  close()
              }}
            >
              {labels.apply}
            </Button>
          </React.Fragment>
        )
      }
    >
      <TimePanel
        minuteStep={minuteStep}
        scrollRequest={scrollRequest}
        value={draft}
        onValueChange={setDraft}
        readOnly={readOnly}
        labels={labels}
        locale={locale}
        hourCycle={hourCycle}
      />
    </PickerPanel>
  )
}

export {
  TimePicker,
  TimePickerClear,
  TimePickerContent,
  TimePickerGroup,
  TimePickerIcon,
  TimePickerLabel,
  TimePickerTrigger,
  TimePickerValue,
}
export type {
  TimePickerChangeEventDetails,
  TimePickerChangeEventReason,
  TimePickerClearProps,
  TimePickerContentProps,
  TimePickerGroupProps,
  TimePickerIconProps,
  TimePickerLabelProps,
  TimePickerProps,
  TimePickerTriggerProps,
  TimePickerValueProps,
}
