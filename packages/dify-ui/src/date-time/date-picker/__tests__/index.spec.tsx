import { arTN } from '@daypicker/react/locale/ar-TN'
import { zhCN } from '@daypicker/react/locale/zh-CN'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../../test-utils/a11y-test'
import { Button } from '../../../button'
import { DirectionProvider } from '../../../direction-provider'
import {
  DateTimePicker,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '../../date-time-picker'
import {
  TimePicker,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
} from '../../time-picker'
import {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerGroup,
  DatePickerIcon,
  DatePickerLabel,
  DatePickerTrigger,
  DatePickerValue,
} from '../index'

it('confirms the selected day without clearing it or emitting a duplicate change', async () => {
  const changed = vi.fn()
  const screen = await render(
    <DatePicker defaultValue="2025-01-15" onValueChange={changed}>
      <DatePickerLabel className="sr-only">Date</DatePickerLabel>
      <DatePickerTrigger />
      <DatePickerContent />
    </DatePicker>,
  )
  const trigger = screen.getByRole('button', { name: 'Date Jan 15, 2025' })
  await trigger.click()
  await userEvent.keyboard('{Enter}')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  expect(changed).not.toHaveBeenCalled()
})

it('applies truncation layout styles on DatePickerValue and merges caller className', async () => {
  const screen = await render(
    <div style={{ width: '160px' }}>
      <DatePicker defaultValue="2025-01-15">
        <DatePickerLabel className="sr-only">Date</DatePickerLabel>
        <DatePickerTrigger className="w-full">
          <DatePickerValue data-testid="picker-value" className="text-end">
            A very long formatted date label that should truncate
          </DatePickerValue>
          <DatePickerIcon />
        </DatePickerTrigger>
      </DatePicker>
    </div>,
  )

  const style = getComputedStyle(screen.getByTestId('picker-value').element())
  expect(style.minWidth).toBe('0px')
  expect(style.flexGrow).toBe('1')
  expect(style.overflow).toBe('hidden')
  expect(style.textOverflow).toBe('ellipsis')
  expect(style.whiteSpace).toBe('nowrap')
  expect(style.textAlign).toBe('end')
})

it('preserves localized today and selection semantics in the styled day button', async () => {
  vi.setSystemTime(new Date('2026-09-28T12:00:00Z'))
  try {
    const screen = await render(
      <DatePicker locale={zhCN} defaultValue="2026-09-28">
        <DatePickerLabel className="sr-only">Date</DatePickerLabel>
        <DatePickerTrigger />
        <DatePickerContent />
      </DatePicker>,
    )
    await screen.getByRole('button', { name: /^Date / }).click()
    const today = screen.getByRole('button', { name: '28: 今天，2026年9月28日 星期一，已选择' })
    await expect.element(today).toHaveAttribute('aria-current', 'date')
    await expect.element(today).toHaveTextContent('28')
    await expect.element(today).toHaveFocus()
    await userEvent.keyboard('{ArrowRight}')
    await expect
      .element(screen.getByRole('button', { name: '29: 2026年9月29日 星期二' }))
      .not.toHaveAttribute('aria-current')
  } finally {
    vi.useRealTimers()
  }
})

it('separates the focus outline from the selected day fill with an inner band', async () => {
  const screen = await render(
    <div>
      <DatePicker defaultValue="2025-01-15">
        <DatePickerLabel>Date</DatePickerLabel>
        <DatePickerTrigger />
        <DatePickerContent />
      </DatePicker>
      <span data-testid="token" style={{ color: 'var(--color-components-button-primary-text)' }} />
    </div>,
  )
  const bandColor = getComputedStyle(screen.getByTestId('token').element()).color
  const trigger = screen.getByRole('button', { name: /^Date / })
  trigger.element().focus()
  await userEvent.keyboard('{Enter}')

  const selected = screen.getByRole('button', { name: /Wednesday, January 15th, 2025/ })
  await expect.element(selected).toHaveFocus()
  expect(selected.element().matches(':focus-visible')).toBe(true)
  const selectedStyle = getComputedStyle(selected.element())
  expect(selectedStyle.outlineStyle).toBe('solid')
  expect(selectedStyle.boxShadow).toContain(`${bandColor} 0px 0px 0px 1px inset`)

  await userEvent.keyboard('{ArrowRight}')
  const nextDay = screen.getByRole('button', { name: /Thursday, January 16th, 2025/ })
  await expect.element(nextDay).toHaveFocus()
  const nextDayStyle = getComputedStyle(nextDay.element())
  expect(nextDayStyle.outlineStyle).toBe('solid')
  expect(nextDayStyle.boxShadow).not.toContain('inset')
})

it('updates a controlled date via keyboard navigation and returns focus to the trigger', async () => {
  function ControlledDatePicker() {
    const [value, setValue] = React.useState<string | null>('2025-01-15')
    return (
      <DatePicker value={value} onValueChange={setValue}>
        <DatePickerLabel>Start date</DatePickerLabel>
        <DatePickerGroup>
          <DatePickerTrigger />
          <DatePickerClear aria-label="Clear start date" />
        </DatePickerGroup>
        <DatePickerContent />
      </DatePicker>
    )
  }

  const screen = await render(<ControlledDatePicker />)
  await expect
    .element(screen.getByRole('button', { name: 'Clear start date' }))
    .toHaveAttribute('type', 'button')
  const trigger = screen.getByRole('button', { name: /^Start date / })
  await expect.element(trigger).toHaveAccessibleName('Start date Jan 15, 2025')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.click()
  await expect
    .element(screen.getByRole('button', { name: /Wednesday, January 15th, 2025/ }))
    .toHaveFocus()
  await userEvent.keyboard('{ArrowRight}{Enter}')
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAccessibleName('Start date Jan 16, 2025')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
})

it('supports native form validation, label focus, FormData submission, and reset across pickers', async () => {
  function NativeFormExample() {
    const id = React.useId()
    const [submitted, setSubmitted] = React.useState<Record<string, FormDataEntryValue> | null>(
      null,
    )
    return (
      <form
        aria-label="Schedule"
        onSubmit={(event) => {
          event.preventDefault()
          setSubmitted(Object.fromEntries(new FormData(event.currentTarget)))
        }}
        onReset={() => setSubmitted(null)}
      >
        <fieldset>
          <legend>Schedule</legend>
          <div>
            <DatePicker name="date" required validationMessage="Choose a start date.">
              <DatePickerLabel>Start date (required)</DatePickerLabel>
              <DatePickerTrigger aria-describedby={`${id}-date-help`} />
              <DatePickerContent />
            </DatePicker>
            <p id={`${id}-date-help`}>Choose a calendar date; no time zone is stored.</p>
          </div>
          <div>
            <TimePicker name="time" defaultValue="13:30">
              <TimePickerLabel>Start time</TimePickerLabel>
              <TimePickerTrigger />
              <TimePickerContent />
            </TimePicker>
          </div>
          <div>
            <DateTimePicker
              name="reminder"
              timeZone="UTC"
              defaultValue={new Date('2025-01-15T13:30:00Z')}
            >
              <DateTimePickerLabel>Reminder (UTC)</DateTimePickerLabel>
              <DateTimePickerTrigger />
              <DateTimePickerContent />
            </DateTimePicker>
          </div>
        </fieldset>
        <Button type="submit">Save</Button>
        <Button type="reset" variant="secondary">
          Reset
        </Button>
        {submitted && <output aria-label="Submitted values">{JSON.stringify(submitted)}</output>}
      </form>
    )
  }

  const screen = await render(<NativeFormExample />)
  const trigger = screen.getByRole('button', { name: /^Start date \(required\) / })
  await expect.element(trigger).toHaveAccessibleName('Start date (required) Select date')
  await screen.getByRole('button', { name: 'Save' }).click()
  await expect
    .element(screen.getByRole('status', { name: 'Submitted values' }))
    .not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAttribute('aria-invalid', 'true')
  await expect
    .element(trigger)
    .toHaveAccessibleDescription(
      /Choose a calendar date; no time zone is stored.*Choose a start date/,
    )

  for (const [label, name] of [
    ['Start date (required)', 'Start date (required) Select date'],
    ['Start time', /^Start time\b/],
    ['Reminder (UTC)', /^Reminder \(UTC\)/],
  ] as const) {
    await screen.getByText(label, { exact: true }).click()
    const field = screen.getByRole('button', { name })
    await expect.element(field).toHaveFocus()
    await expect.element(field).toHaveAttribute('aria-expanded', 'false')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  }

  await screen.getByText('Start date (required)', { exact: true }).click()
  await userEvent.keyboard('{Enter}')
  const dialog = screen.getByRole('dialog', { name: 'Start date (required)' })
  await expect.element(dialog).toBeVisible()
  await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true)
  await userEvent.keyboard('{Enter}')
  await expect.element(trigger).toHaveFocus()
  await screen.getByRole('button', { name: 'Save' }).click()

  const submitted = screen.getByRole('status', { name: 'Submitted values' })
  await expect.element(submitted).toBeVisible()
  const values = JSON.parse(submitted.element().textContent ?? '') as {
    date?: string
    time?: string
    reminder?: string
  }
  expect(Object.keys(values).sort()).toEqual(['date', 'reminder', 'time'])
  expect(values.date).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  expect(values.time).toBe('13:30')
  expect(values.reminder).toBe('2025-01-15T13:30:00.000Z')

  await screen.getByRole('button', { name: 'Reset' }).click()
  await expect.element(trigger).toHaveAccessibleName('Start date (required) Select date')
  await expect.element(trigger).not.toHaveAttribute('aria-invalid', 'true')
  await expect
    .element(screen.getByRole('status', { name: 'Submitted values' }))
    .not.toBeInTheDocument()
})

it('places RTL month and year columns in reading order and steps Escape back to the trigger', async () => {
  const screen = await render(
    <div dir="rtl">
      <DirectionProvider direction="rtl">
        <DatePicker locale={arTN} defaultValue="2025-01-15">
          <DatePickerLabel className="sr-only">Start date</DatePickerLabel>
          <DatePickerTrigger />
          <DatePickerContent dir="rtl" />
        </DatePicker>
      </DirectionProvider>
    </div>,
  )
  const trigger = screen.getByRole('button', { name: /^Start date / })
  await trigger.click()
  await expect.element(screen.getByRole('dialog', { name: 'Start date' })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: /^15: الأربعاء، 15 جانفي 2025/ }))
    .toHaveFocus()
  await userEvent.keyboard('{ArrowLeft}')
  await expect
    .element(screen.getByRole('button', { name: '16: الخميس، 16 جانفي 2025' }))
    .toHaveFocus()
  await userEvent.keyboard('{ArrowRight}')
  await expect
    .element(screen.getByRole('button', { name: /^15: الأربعاء، 15 جانفي 2025/ }))
    .toHaveFocus()

  const heading = screen.getByRole('button', { name: /Choose month and year:/ })
  await heading.click()
  const months = screen.getByRole('listbox', { name: 'Month' })
  const years = screen.getByRole('listbox', { name: 'Year' })
  await expect.element(months).toBeVisible()
  expect(months.element().getBoundingClientRect().left).toBeGreaterThan(
    years.element().getBoundingClientRect().left,
  )

  await userEvent.keyboard('{Escape}')
  await expect.element(heading).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByRole('grid')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
})

describe('accessibility', () => {
  it('has no axe violations with the calendar popup open across light and dark themes', async () => {
    await expectA11yThemes({
      render: () => (
        <DatePicker defaultValue="2025-01-15">
          <DatePickerLabel>Start date</DatePickerLabel>
          <DatePickerGroup>
            <DatePickerTrigger />
            <DatePickerClear aria-label="Clear start date" />
          </DatePickerGroup>
          <DatePickerContent />
        </DatePicker>
      ),
      play: async ({ screen }) => {
        await screen.getByRole('button', { name: 'Start date Jan 15, 2025' }).click()
        const dialog = screen.getByRole('dialog', { name: 'Start date' })
        await expect.element(screen.getByRole('grid')).toBeVisible()
        await expect.poll(() => Number(getComputedStyle(dialog.element()).opacity)).toBe(1)
      },
    })
  })

  it('has no axe violations in the month and year selector across light and dark themes', async () => {
    await expectA11yThemes({
      render: () => (
        <DatePicker defaultValue="2025-01-15">
          <DatePickerLabel>Start date</DatePickerLabel>
          <DatePickerTrigger />
          <DatePickerContent />
        </DatePicker>
      ),
      play: async ({ screen }) => {
        await screen.getByRole('button', { name: 'Start date Jan 15, 2025' }).click()
        await screen.getByRole('button', { name: /Choose month and year:/ }).click()
        await expect.element(screen.getByRole('listbox', { name: 'Month' })).toBeVisible()
      },
    })
  })
})
