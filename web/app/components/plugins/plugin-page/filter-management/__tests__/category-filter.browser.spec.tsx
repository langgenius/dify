import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import CategoriesFilter from '../category-filter'

// boundary: Use the shipped English copy so category labels differ from their keys.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: pluginCopy } = await import('@/i18n/locales/en-US/plugin.json')
  const { default: commonCopy } = await import('@/i18n/locales/en-US/common.json')
  const translations = Object.fromEntries(
    Object.entries({ plugin: pluginCopy, common: commonCopy }).flatMap(([namespace, copy]) =>
      Object.entries(copy).map(([key, value]) => [`${namespace}.${key}`, value]),
    ),
  )
  return { ...original, ...createReactI18nextMock(translations) }
})

function CategoriesExample({ initialValue = [] }: { initialValue?: string[] }) {
  const [categories, setCategories] = useState(initialValue)
  return (
    <>
      <CategoriesFilter value={categories} onChange={setCategories} />
      <output aria-label="Selected categories">{JSON.stringify(categories)}</output>
    </>
  )
}

const trigger = (name: string) => page.getByRole('combobox', { name, exact: true })
const search = () => page.getByRole('searchbox', { name: 'Search Categories' })
const option = (name: string) => page.getByRole('option', { name, exact: true })
const selected = () => page.getByRole('status', { name: 'Selected categories' })

beforeEach(async () => {
  await page.viewport(800, 600)
})

it('matches the typed query case-insensitively against displayed category names', async () => {
  await render(<CategoriesExample />)
  await trigger('All Categories').click()
  await expect.element(search()).toHaveFocus()
  await search().fill('data sources')
  await expect.element(option('Data Sources')).toBeVisible()
  await expect.element(option('Models')).not.toBeInTheDocument()
  await search().fill('AGENT STRATEGIES')
  await expect.element(option('Agent Strategies')).toBeVisible()
  await expect.element(option('Data Sources')).not.toBeInTheDocument()
})

it('shows an empty message when no category matches', async () => {
  await render(<CategoriesExample />)
  await trigger('All Categories').click()
  await search().fill('agent-strategy')
  await expect.element(page.getByText('No data')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

it('selects and removes categories and summarizes them on the trigger', async () => {
  await render(<CategoriesExample />)
  await trigger('All Categories').click()
  await option('Tools').click()
  await option('Models').click()
  await option('Data Sources').click()

  await expect.element(selected()).toHaveTextContent('["tool","model","datasource"]')
  await expect.element(option('Tools')).toHaveAttribute('aria-selected', 'true')
  await expect.element(trigger('Tools, Models +1 Categories')).toHaveTextContent('Tools, Models+1')

  await option('Tools').click()
  await expect.element(selected()).toHaveTextContent('["model","datasource"]')
  await expect.element(trigger('Models, Data Sources Categories')).toBeVisible()
})

it('supports keyboard selection, resets the query on close, and keeps focus on the trigger', async () => {
  await render(<CategoriesExample />)
  await trigger('All Categories').click()
  await expect.element(search()).toHaveFocus()
  await search().fill('data')
  await expect.element(option('Data Sources')).toBeVisible()
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(option('Data Sources')).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')

  await expect.element(selected()).toHaveTextContent('["datasource"]')
  await expect.element(search()).toHaveValue('')
  await search().fill('mod')
  await expect.element(option('Models')).toBeVisible()
  await userEvent.keyboard('{Escape}')

  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(trigger('Data Sources Categories')).toHaveFocus()

  await trigger('Data Sources Categories').click()
  await expect.element(search()).toHaveValue('')
  await expect.element(option('Tools')).toBeVisible()
})

it('returns keyboard focus to the trigger after clearing the selection', async () => {
  await render(<CategoriesExample initialValue={['tool', 'model', 'extension']} />)
  await userEvent.tab()
  await expect.element(trigger('Tools, Models +1 Categories')).toHaveFocus()
  await userEvent.tab()
  const clear = page.getByRole('button', { name: 'Clear All Categories' })
  await expect.element(clear).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  await expect.element(clear).not.toBeInTheDocument()
  await expect.element(selected()).toHaveTextContent('[]')
  await expect.element(trigger('All Categories')).toHaveFocus()
})
