import type { FilterComboboxOption } from '..'
import { ComboboxTrigger } from '@langgenius/dify-ui/combobox'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FilterCombobox, FilterComboboxContent } from '..'

const options: FilterComboboxOption[] = [
  { value: 'datasource', label: 'Data Sources' },
  { value: 'agent-strategy', label: 'Agent Strategies' },
  { value: 'model', label: 'Models' },
]

function Example() {
  const [value, setValue] = useState<string[]>([])
  return (
    <>
      <FilterCombobox options={options} value={value} onValueChange={setValue}>
        <ComboboxTrigger aria-label="Categories" className="size-7">
          <span aria-hidden className="i-ri-filter-3-line block size-4" />
        </ComboboxTrigger>
        <FilterComboboxContent
          label="Categories"
          searchLabel="Search categories"
          emptyText="No categories"
        />
      </FilterCombobox>
      <output aria-label="Selected categories">{JSON.stringify(value)}</output>
    </>
  )
}

const trigger = () => page.getByRole('combobox', { name: 'Categories' })
const search = () => page.getByRole('combobox', { name: 'Search categories' })
const option = (name: string) => page.getByRole('option', { name })
const selected = () => page.getByRole('status', { name: 'Selected categories' })

it('matches the typed query against option labels rather than values', async () => {
  await render(<Example />)
  await trigger().click()
  await search().fill('data sources')
  await expect.element(option('Data Sources')).toBeVisible()
  await expect.element(option('Models')).not.toBeInTheDocument()
  await search().fill('agent-strategy')
  await expect.element(page.getByText('No categories')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

it('keeps the popup open while toggling options by pointer and keyboard', async () => {
  await render(<Example />)
  await trigger().click()
  await expect.element(search()).toHaveFocus()
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(option('Data Sources')).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(selected()).toHaveTextContent('["datasource"]')
  await option('Models').click()
  await expect.element(selected()).toHaveTextContent('["datasource","model"]')
  await expect.element(option('Models')).toHaveAttribute('aria-selected', 'true')
  await option('Data Sources').click()
  await expect.element(selected()).toHaveTextContent('["model"]')
  await expect.element(page.getByRole('listbox', { name: 'Categories' })).toBeVisible()
})

async function openPopupBounds() {
  await render(<Example />)
  await trigger().click()
  const popup = page.getByRole('dialog', { name: 'Categories' })
  await expect.element(popup).not.toHaveAttribute('data-starting-style')
  return popup.element().getBoundingClientRect()
}

it('widens the popup of a narrow trigger to a readable width', async () => {
  await page.viewport(800, 600)
  const bounds = await openPopupBounds()
  expect(bounds.width).toBe(240)
})

it('keeps the popup of a narrow trigger inside a narrow viewport', async () => {
  await page.viewport(200, 600)
  const bounds = await openPopupBounds()
  expect(bounds.left).toBeGreaterThanOrEqual(0)
  expect(bounds.right).toBeLessThanOrEqual(200)
  expect(bounds.width).toBeGreaterThan(trigger().element().getBoundingClientRect().width)
})
