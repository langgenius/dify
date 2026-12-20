import type { SelectChangeEventDetails } from '@langgenius/dify-ui/select'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { timezones } from '@/utils/timezone'
import { TimezoneSelect } from '../timezone-select'

const getTimezone = (value: string) => {
  const timezone = timezones.find((item) => item.value === value)
  if (!timezone) throw new Error(`Missing timezone: ${value}`)
  return timezone
}

const shanghai = getTimezone('Asia/Shanghai')
const tokyo = getTimezone('Asia/Tokyo')
const niue = getTimezone('Pacific/Niue')

async function renderTimezoneSelect({
  initialValue = shanghai.value,
  label = 'Time Zone',
  readOnly = false,
}: {
  initialValue?: string | null
  label?: string
  readOnly?: boolean
} = {}) {
  onTestFinished(guardUnexpectedFetch())
  const onValueChange = vi.fn<(value: string, details: SelectChangeEventDetails) => void>()

  function Owner() {
    const [value, setValue] = useState<string | null>(initialValue)
    return (
      <div className="w-80">
        <TimezoneSelect
          label={label}
          value={value}
          readOnly={readOnly}
          onValueChange={(nextValue, details) => {
            onValueChange(nextValue, details)
            setValue(nextValue)
          }}
        />
      </div>
    )
  }

  const screen = await render(<Owner />)
  onTestFinished(() => screen.unmount())
  return { screen, onValueChange }
}

const getTrigger = (label = 'Time Zone') => page.getByRole('combobox', { name: label, exact: true })
const getPopup = (label = 'Time Zone') => page.getByRole('dialog', { name: label, exact: true })
const getSearchInput = () =>
  page.getByRole('searchbox', { name: 'accountSettings.account.timezoneSearchPlaceholder' })

it('associates the visible label with the trigger and popup and renders a placeholder for unsupported values', async () => {
  const { screen } = await renderTimezoneSelect({ initialValue: 'Unsupported/Timezone' })
  const trigger = getTrigger()

  await expect.element(trigger).toHaveTextContent('common.placeholder.select')
  await screen.getByText('Time Zone', { exact: true }).click()
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')

  await trigger.click()
  await expect.element(getPopup()).toBeVisible()
  await expect.element(getSearchInput()).toHaveFocus()
})

it('filters case-insensitively by display name and IANA ID and clears only the query via SelectClear', async () => {
  const { onValueChange } = await renderTimezoneSelect()
  const trigger = getTrigger()
  await expect.element(trigger).toHaveTextContent(shanghai.name)

  await trigger.click()
  const search = getSearchInput()
  await expect.element(search).toHaveFocus()
  await expect.element(search).toHaveAttribute('spellcheck', 'false')
  await expect.element(search).toHaveAttribute('enterkeyhint', 'search')

  // Filter by display name with mixed case and surrounding whitespace
  await search.fill('  bEiJiNg  ')
  await expect.element(page.getByRole('option', { name: shanghai.name })).toBeVisible()
  await expect.element(page.getByRole('option', { name: niue.name })).not.toBeInTheDocument()

  // Filter by IANA ID case-insensitively
  await search.fill('asia/tokyo')
  await expect.element(page.getByRole('option', { name: tokyo.name })).toBeVisible()
  await expect.element(page.getByRole('option', { name: shanghai.name })).not.toBeInTheDocument()

  // Clear query via SelectClear without changing the selected value or losing input focus
  const clearButton = getPopup().element().querySelector('button')
  expect(clearButton).not.toBeNull()
  await userEvent.click(clearButton!)
  await expect.element(search).toHaveValue('')
  await expect.element(search).toHaveFocus()
  await expect.element(page.getByRole('option', { name: shanghai.name })).toBeVisible()
  await expect.element(page.getByRole('option', { name: niue.name })).toBeVisible()
  await expect.element(trigger).toHaveTextContent(shanghai.name)
  expect(onValueChange).not.toHaveBeenCalled()
})

it('shows the empty state for unmatched queries and closes on Escape without changing selection', async () => {
  const { onValueChange } = await renderTimezoneSelect()
  const trigger = getTrigger()

  await trigger.click()
  const search = getSearchInput()
  await expect.element(search).toHaveFocus()

  await search.fill('no-such-timezone')
  await expect.element(page.getByText('accountSettings.account.timezoneNoResults')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()

  await userEvent.keyboard('{Escape}')
  await expect.element(getPopup()).not.toBeInTheDocument()
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveTextContent(shanghai.name)
  expect(onValueChange).not.toHaveBeenCalled()
})

it('selects a filtered timezone via keyboard navigation and via pointer click', async () => {
  const { onValueChange } = await renderTimezoneSelect()
  const trigger = getTrigger()

  // Keyboard selection
  await trigger.click()
  const search = getSearchInput()
  await expect.element(search).toHaveFocus()
  await search.fill('asia/tokyo')
  const tokyoOption = page.getByRole('option', { name: tokyo.name })
  await expect.element(tokyoOption).toBeVisible()

  await userEvent.keyboard('{ArrowDown}')
  await expect.element(tokyoOption).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')

  await expect.element(getPopup()).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveTextContent(tokyo.name)
  expect(onValueChange).toHaveBeenCalledTimes(1)
  expect(onValueChange.mock.calls[0]?.[0]).toBe(tokyo.value)
  expect(onValueChange.mock.calls[0]?.[1]?.reason).toBe('item-press')

  // Pointer selection
  await trigger.click()
  await expect.element(search).toHaveValue('')
  await search.fill('Pacific/Niue')
  const niueOption = page.getByRole('option', { name: niue.name })
  await expect.element(niueOption).toBeVisible()
  await niueOption.click()

  await expect.element(getPopup()).not.toBeInTheDocument()
  await expect.element(trigger).toHaveTextContent(niue.name)
  expect(onValueChange).toHaveBeenCalledTimes(2)
  expect(onValueChange.mock.calls[1]?.[0]).toBe(niue.value)
})
