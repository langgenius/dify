import { arTN } from '@daypicker/react/locale/ar-TN'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../../test-utils/a11y-test'
import { DirectionProvider } from '../../../direction-provider'
import {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerGroup,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '../index'

it('keeps the natural calendar and month-picker height around a centered mobile trigger', async () => {
  const viewport = { width: window.innerWidth, height: window.innerHeight }
  await page.viewport(390, 640)
  try {
    const screen = await render(
      <div style={{ position: 'fixed', top: 318, left: 40 }}>
        <DateTimePicker timeZone="UTC" defaultValue={new Date('2025-01-15T13:30:00Z')}>
          <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
          <DateTimePickerTrigger />
          <DateTimePickerContent />
        </DateTimePicker>
      </div>,
    )
    const trigger = screen.getByRole('button', { name: /^Meeting / })
    await trigger.click()
    const popup = screen.getByRole('dialog', { name: 'Meeting', exact: true }).element()
    await expect.poll(() => popup.getBoundingClientRect().height).toBe(292)
    function expectVisiblePanel() {
      const bounds = popup.getBoundingClientRect()
      expect(bounds.top).toBeGreaterThanOrEqual(0)
      expect(bounds.bottom).toBeLessThanOrEqual(window.innerHeight)
      const anchor = trigger.element().getBoundingClientRect()
      expect(bounds.bottom <= anchor.top - 8 || bounds.top >= anchor.bottom + 8).toBe(true)
      expect(popup.scrollHeight).toBe(popup.clientHeight)
      const apply = screen
        .getByRole('button', { name: 'OK', exact: true })
        .element()
        .getBoundingClientRect()
      expect(apply.bottom).toBeLessThanOrEqual(bounds.bottom)
    }
    expectVisiblePanel()
    const overflowingElements = [...popup.querySelectorAll<HTMLElement>('*')].filter(
      (element) =>
        getComputedStyle(element).overflowY === 'auto' &&
        element.scrollHeight !== element.clientHeight,
    )
    expect(overflowingElements).toEqual([])
    await screen.getByRole('button', { name: /Choose month and year:/ }).click()
    expect(popup.getBoundingClientRect().height).toBe(292)
    expectVisiblePanel()
    expect(screen.getByRole('listbox', { name: 'Month' }).element().clientHeight).toBe(192)
    await screen.getByRole('button', { name: /Choose month and year:/ }).click()
    await screen.getByRole('button', { name: /Pick Time:/ }).click()
    expectVisiblePanel()
    expect(screen.getByRole('listbox', { name: 'Hour' }).element().clientHeight).toBe(192)
    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('button', { name: /^Meeting / })).toHaveFocus()
  } finally {
    await page.viewport(viewport.width, viewport.height)
  }
})

it.each([
  ['31: Tuesday, December 31st, 2024', 'December 2024', '2024-12-31'],
  ['1: Saturday, February 1st, 2025', 'February 2025', '2025-02-01'],
])('navigates to %s on selection and commits only on OK', async (day, month, date) => {
  const changed = vi.fn()
  const screen = await render(
    <DateTimePicker
      timeZone="UTC"
      defaultValue={new Date('2025-01-15T13:30:00Z')}
      onValueChange={changed}
    >
      <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
      <DateTimePickerTrigger />
      <DateTimePickerContent />
    </DateTimePicker>,
  )
  const trigger = screen.getByRole('button', { name: 'Meeting Jan 15, 2025, 1:30 PM' })
  await trigger.click()
  await screen.getByRole('button', { name: day, exact: true }).click()
  await expect.element(screen.getByRole('grid', { name: month })).toBeInTheDocument()
  await expect.element(screen.getByRole('status')).toHaveTextContent(month)
  await expect.element(screen.getByRole('button', { name: `${day}, selected` })).toHaveFocus()
  await expect.element(trigger).toBeInTheDocument()
  expect(changed).not.toHaveBeenCalled()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await trigger.click()
  await expect.element(screen.getByRole('grid', { name: 'January 2025' })).toBeInTheDocument()
  await screen.getByRole('button', { name: day, exact: true }).click()
  await screen.getByRole('button', { name: 'OK' }).click()
  expect(changed).toHaveBeenCalledExactlyOnceWith(
    new Date(`${date}T13:30:00Z`),
    expect.objectContaining({ reason: 'item-press' }),
  )
})

it.each([
  ['2026-02-15', 258],
  ['2025-01-15', 292],
  ['2025-03-15', 326],
] as const)(
  'preserves the %s calendar height when toggling month selection',
  async (date, height) => {
    const screen = await render(
      <DateTimePicker timeZone="UTC" defaultValue={new Date(`${date}T13:30:00Z`)}>
        <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
        <DateTimePickerTrigger />
        <DateTimePickerContent />
      </DateTimePicker>,
    )
    await screen.getByRole('button', { name: /^Meeting / }).click()
    const popup = screen.getByRole('dialog', { name: 'Meeting', exact: true }).element()
    await expect.poll(() => popup.getBoundingClientRect().height).toBe(height)
    await screen.getByRole('button', { name: /Choose month and year:/ }).click()
    expect(popup.getBoundingClientRect().height).toBe(height)
    expect(popup.scrollHeight).toBe(popup.clientHeight)
    const footer = screen.getByRole('button', { name: 'OK' }).element().getBoundingClientRect()
    expect(footer.bottom).toBeLessThanOrEqual(popup.getBoundingClientRect().bottom)
    await screen.getByRole('button', { name: /Choose month and year:/ }).click()
    await expect.element(screen.getByRole('grid')).toBeInTheDocument()
    expect(popup.getBoundingClientRect().height).toBe(height)
  },
)

it.each(['ltr', 'rtl'] as const)(
  'keeps focused time options visible after switching a height-limited %s popup',
  async (direction) => {
    const screen = await render(
      <DirectionProvider direction={direction}>
        <DateTimePicker timeZone="UTC" defaultValue={new Date('2025-01-15T13:30:00Z')}>
          <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
          <DateTimePickerTrigger />
          <DateTimePickerContent style={{ maxHeight: 210 }} />
        </DateTimePicker>
      </DirectionProvider>,
    )
    await screen.getByRole('button', { name: /^Meeting / }).click()
    const calendarPopup = screen.getByRole('dialog', { name: 'Meeting', exact: true }).element()
    await expect.poll(() => calendarPopup.getBoundingClientRect().height).toBe(210)
    const calendarHeight = calendarPopup.getBoundingClientRect().height
    await screen.getByRole('button', { name: /Choose month and year:/ }).click()
    expect(calendarPopup.getBoundingClientRect().height).toBe(calendarHeight)
    await screen.getByRole('button', { name: /Choose month and year:/ }).click()
    await screen.getByRole('button', { name: /Pick Time:/ }).click()
    const hours = screen.getByRole('listbox', { name: 'Hour' })
    const first = hours.getByRole('option', { name: '1', exact: true })
    await expect.element(first).toHaveFocus()
    const popup = screen.getByRole('dialog', { name: 'Meeting', exact: true })
    function fullyVisible(element: Element) {
      const bounds = popup.element().getBoundingClientRect()
      const option = element.getBoundingClientRect()
      return option.top >= bounds.top && option.bottom <= bounds.bottom
    }
    await expect.poll(() => fullyVisible(first.element())).toBe(true)
    expect(fullyVisible(screen.getByRole('button', { name: 'Now', exact: true }).element())).toBe(
      true,
    )
    expect(fullyVisible(screen.getByRole('button', { name: 'OK', exact: true }).element())).toBe(
      true,
    )
    expect(popup.element().scrollHeight).toBe(popup.element().clientHeight)
    expect(hours.element().clientHeight).toBeLessThan(192)
    await userEvent.keyboard('{End}')
    const last = hours.getByRole('option', { name: '12', exact: true })
    await expect.element(last).toHaveFocus()
    await expect.poll(() => fullyVisible(last.element())).toBe(true)
    expect(hours.element().scrollTop).toBe((last.element() as HTMLElement).offsetTop)
  },
)

describe('DateTimePicker', () => {
  it('focuses the selected day on opening and after returning from the time view', async () => {
    const screen = await render(
      <DateTimePicker timeZone="UTC" defaultValue={new Date('2025-01-15T13:30:00Z')}>
        <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
        <DateTimePickerTrigger />
        <DateTimePickerContent />
      </DateTimePicker>,
    )
    await screen.getByRole('button', { name: 'Meeting Jan 15, 2025, 1:30 PM' }).click()
    const selectedDay = screen.getByRole('button', {
      name: '15: Wednesday, January 15th, 2025, selected',
    })
    await expect.element(selectedDay).toHaveFocus()

    await screen.getByRole('button', { name: 'Pick Time: 1:30 PM' }).click()
    await expect
      .element(screen.getByRole('listbox', { name: 'Hour' }).getByRole('option', { name: '1' }))
      .toHaveFocus()
    await screen.getByRole('button', { name: 'Pick Date' }).click()

    await expect.element(selectedDay).toHaveFocus()
  })

  it('discards a draft on Escape and leaves the existing instant unchanged on OK', async () => {
    const original = new Date('2024-11-03T06:30:00.000Z')
    const onValueChange = vi.fn()
    const screen = await render(
      <DateTimePicker timeZone="America/New_York" value={original} onValueChange={onValueChange}>
        <DateTimePickerLabel className="sr-only">Meeting time</DateTimePickerLabel>
        <DateTimePickerTrigger />
        <DateTimePickerContent />
      </DateTimePicker>,
    )

    await screen.getByRole('button', { name: /Meeting time / }).click()
    await expect.element(screen.getByRole('grid')).toBeInTheDocument()
    await screen.getByRole('button', { name: /Pick Time:/ }).click()
    await expect.element(screen.getByRole('listbox', { name: 'Hour' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(onValueChange).not.toHaveBeenCalled()

    await screen.getByRole('button', { name: /Meeting time / }).click()
    await screen.getByRole('button', { name: /Pick Time:/ }).click()
    await screen.getByRole('button', { name: 'OK' }).click()
    expect(onValueChange).not.toHaveBeenCalled()
  })

  it('opens a read-only picker for browsing both views without editing', async () => {
    const onValueChange = vi.fn()
    const screen = await render(
      <DateTimePicker
        readOnly
        timeZone="UTC"
        defaultValue={new Date('2025-01-15T13:30:00Z')}
        onValueChange={onValueChange}
      >
        <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
        <DateTimePickerTrigger />
        <DateTimePickerContent />
      </DateTimePicker>,
    )
    await screen.getByRole('button', { name: 'Meeting Jan 15, 2025, 1:30 PM' }).click()
    await expect.element(screen.getByRole('grid')).toHaveAttribute('aria-readonly', 'true')
    await screen.getByRole('button', { name: /January 20th/ }).click()
    await expect
      .element(screen.getByRole('button', { name: /January 15th, 2025, selected/ }))
      .toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'OK' })).not.toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Now' })).not.toBeInTheDocument()

    await screen.getByRole('button', { name: 'Pick Time: 1:30 PM' }).click()
    await expect
      .element(screen.getByRole('listbox', { name: 'Hour' }))
      .toHaveAttribute('aria-readonly', 'true')
    await expect.element(screen.getByRole('button', { name: 'OK' })).not.toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Pick Date' })).toBeInTheDocument()
    expect(onValueChange).not.toHaveBeenCalled()
  })
})

it('rejects a daylight-saving gap and lets the user repair it before committing', async () => {
  const changed = vi.fn<(value: Date | null) => void>()
  const screen = await render(
    <DateTimePicker
      timeZone="America/New_York"
      defaultValue={new Date('2025-03-09T06:30:00Z')}
      onValueChange={changed}
    >
      <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
      <DateTimePickerTrigger />
      <DateTimePickerContent />
    </DateTimePicker>,
  )
  await screen.getByRole('button', { name: /^Meeting / }).click()
  await screen.getByRole('button', { name: /Pick Time:/ }).click()
  await screen
    .getByRole('listbox', { name: 'Hour' })
    .getByRole('option', { name: '2', exact: true })
    .click()
  await expect
    .element(screen.getByRole('status'))
    .toHaveTextContent('This date or time is unavailable.')
  await expect.element(screen.getByRole('button', { name: 'OK', exact: true })).toBeDisabled()
  expect(changed).not.toHaveBeenCalled()
  await screen
    .getByRole('listbox', { name: 'Hour' })
    .getByRole('option', { name: '3', exact: true })
    .click()
  await screen.getByRole('button', { name: 'OK', exact: true }).click()
  expect(changed.mock.calls[0]?.[0]?.toISOString()).toBe('2025-03-09T07:30:00.000Z')
})

it.each([
  ['Asia/Shanghai', '10:23 PM'],
  ['America/New_York', '10:23 AM'],
])(
  'keeps Now in the draft and commits the current instant in %s',
  async (timeZone, displayTime) => {
    vi.setSystemTime(new Date('2026-09-28T14:23:00Z'))
    try {
      const changed = vi.fn()
      const screen = await render(
        <DateTimePicker
          timeZone={timeZone}
          defaultValue={new Date('2025-01-15T13:30:00Z')}
          onValueChange={changed}
        >
          <DateTimePickerLabel className="sr-only">Meeting</DateTimePickerLabel>
          <DateTimePickerTrigger />
          <DateTimePickerContent />
        </DateTimePicker>,
      )
      await screen.getByRole('button', { name: /^Meeting / }).click()
      await screen.getByRole('button', { name: 'Now' }).click()
      await expect
        .element(screen.getByRole('button', { name: `Pick Time: ${displayTime}` }))
        .toBeInTheDocument()
      expect(changed).not.toHaveBeenCalled()
      await screen.getByRole('button', { name: 'OK' }).click()
      expect(changed).toHaveBeenCalledExactlyOnceWith(
        new Date('2026-09-28T14:23:00Z'),
        expect.objectContaining({ reason: 'item-press' }),
      )
      await expect
        .element(screen.getByRole('button', { name: `Meeting Sep 28, 2026, ${displayTime}` }))
        .toHaveFocus()
    } finally {
      vi.useRealTimers()
    }
  },
)

it('stages date and time edits in a controlled picker and commits them on OK', async () => {
  function ControlledDateTimePicker() {
    const [value, setValue] = React.useState<Date | null>(() => new Date('2025-01-15T13:30:00Z'))
    return (
      <DateTimePicker timeZone="UTC" value={value} onValueChange={setValue}>
        <DateTimePickerLabel>Meeting time</DateTimePickerLabel>
        <DateTimePickerGroup>
          <DateTimePickerTrigger />
          <DateTimePickerClear aria-label="Clear meeting time" />
        </DateTimePickerGroup>
        <DateTimePickerContent />
      </DateTimePicker>
    )
  }

  const screen = await render(<ControlledDateTimePicker />)
  const trigger = screen.getByRole('button', { name: /^Meeting time / })
  await expect.element(trigger).toHaveAccessibleName('Meeting time Jan 15, 2025, 1:30 PM')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.click()
  await screen.getByRole('button', { name: '16: Thursday, January 16th, 2025' }).click()
  await expect.element(trigger).toHaveAccessibleName('Meeting time Jan 15, 2025, 1:30 PM')
  await screen.getByRole('button', { name: /Pick Time:/ }).click()
  const hours = screen.getByRole('listbox', { name: 'Hour' })
  await expect.element(hours.getByRole('option', { name: '1', exact: true })).toHaveFocus()
  await userEvent.keyboard('{ArrowDown}')
  await screen.getByRole('button', { name: 'OK' }).click()
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAccessibleName('Meeting time Jan 16, 2025, 2:30 PM')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
})

it('preserves an RTL time draft across view switches and discards it on Escape', async () => {
  const screen = await render(
    <div dir="rtl">
      <DirectionProvider direction="rtl">
        <DateTimePicker
          locale={arTN}
          timeZone="Asia/Shanghai"
          defaultValue={new Date('2025-01-15T13:30:00Z')}
          hourCycle={24}
        >
          <DateTimePickerLabel className="sr-only">Meeting time</DateTimePickerLabel>
          <DateTimePickerTrigger />
          <DateTimePickerContent dir="rtl" />
        </DateTimePicker>
      </DirectionProvider>
    </div>,
  )
  const trigger = screen.getByRole('button', { name: /^Meeting time / })
  await trigger.click()
  await expect.element(screen.getByRole('dialog', { name: 'Meeting time' })).toBeVisible()
  await screen.getByRole('button', { name: /Pick Time:/ }).click()
  const hours = screen.getByRole('listbox', { name: 'Hour' })
  const minutes = screen.getByRole('listbox', { name: 'Minute' })
  await expect.element(hours).toBeVisible()
  expect(hours.element().getBoundingClientRect().left).toBeGreaterThan(
    minutes.element().getBoundingClientRect().left,
  )
  await expect.element(hours.getByRole('option', { name: '21', exact: true })).toHaveFocus()
  await userEvent.keyboard('{End}{ArrowDown}')
  await expect.element(hours.getByRole('option', { name: '23', exact: true })).toHaveFocus()
  await screen.getByRole('button', { name: 'Pick Date' }).click()
  await expect.element(screen.getByRole('grid')).toBeVisible()
  await screen.getByRole('button', { name: /Pick Time:/ }).click()
  await expect
    .element(screen.getByRole('listbox', { name: 'Hour' }).getByRole('option', { name: '23' }))
    .toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await screen.getByRole('button', { name: /Pick Time:/ }).click()
  await expect
    .element(screen.getByRole('listbox', { name: 'Hour' }).getByRole('option', { name: '21' }))
    .toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
})

describe('accessibility', () => {
  const renderPicker = () => (
    <DateTimePicker timeZone="UTC" defaultValue={new Date('2025-01-15T13:30:00Z')}>
      <DateTimePickerLabel>Meeting time</DateTimePickerLabel>
      <DateTimePickerGroup>
        <DateTimePickerTrigger />
        <DateTimePickerClear aria-label="Clear meeting time" />
      </DateTimePickerGroup>
      <DateTimePickerContent />
    </DateTimePicker>
  )

  it('has no axe violations in the open calendar view across light and dark themes', async () => {
    await expectA11yThemes({
      render: renderPicker,
      play: async ({ screen }) => {
        await screen.getByRole('button', { name: /^Meeting time / }).click()
        const dialog = screen.getByRole('dialog', { name: 'Meeting time' })
        await expect.element(dialog).toBeVisible()
        await expect.poll(() => Number(getComputedStyle(dialog.element()).opacity)).toBe(1)
      },
    })
  })

  it('has no axe violations in the open time view across light and dark themes', async () => {
    await expectA11yThemes({
      render: renderPicker,
      play: async ({ screen }) => {
        await screen.getByRole('button', { name: /^Meeting time / }).click()
        await screen.getByRole('button', { name: /Pick Time:/ }).click()
        await expect.element(screen.getByRole('listbox', { name: 'Hour' })).toBeVisible()
      },
    })
  })

  it('has no axe violations in the month and year view across light and dark themes', async () => {
    await expectA11yThemes({
      render: renderPicker,
      play: async ({ screen }) => {
        await screen.getByRole('button', { name: /^Meeting time / }).click()
        await screen.getByRole('button', { name: /Choose month and year:/ }).click()
        await expect.element(screen.getByRole('listbox', { name: 'Month' })).toBeVisible()
      },
    })
  })
})
