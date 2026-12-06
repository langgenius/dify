import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import pluginTags from '@/i18n/locales/en-US/plugin-tags.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import CatalogLanguagesFilter from '../catalog-languages-filter'
import CatalogTagsFilter from '../catalog-tags-filter'

vi.unmock('react-i18next')

async function renderFilters(searchParams = '') {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { common, plugin, pluginTags } },
  })
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    hasMemory: true,
    searchParams,
  })
  const screen = await render(
    <UrlState>
      <I18nextProvider i18n={i18n}>
        <div aria-label="Catalog filters" role="group">
          <CatalogLanguagesFilter />
          <CatalogTagsFilter />
        </div>
      </I18nextProvider>
    </UrlState>,
  )
  return { onUrlUpdate, screen }
}

describe('Marketplace catalog filters', () => {
  beforeEach(async () => {
    await page.viewport(1000, 700)
    vi.clearAllMocks()
  })

  it('keeps language selections while searching and restores focus after clearing', async () => {
    const { onUrlUpdate, screen } = await renderFilters()
    const trigger = screen.getByRole('button', { name: 'Filter by Languages' })

    await trigger.click()
    const search = screen.getByRole('searchbox', { name: 'Search language' })
    await expect.element(search).toHaveFocus()
    await search.fill('中文')
    await screen.getByRole('checkbox', { name: '中文' }).click()

    await expect.element(screen.getByRole('button', { name: '中文' })).toBeVisible()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('languages'))
      .toBe('zh-Hans')
    await expect.element(screen.getByRole('checkbox', { name: '中文' })).toBeChecked()

    await search.fill('English')
    await screen.getByRole('checkbox', { name: 'English' }).click()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('languages'))
      .toBe('zh-Hans,en')
    await search.fill('')
    await expect.element(screen.getByRole('checkbox', { name: '中文' })).toBeChecked()
    await expect.element(screen.getByRole('checkbox', { name: 'English' })).toBeChecked()
    await userEvent.keyboard('{Escape}')
    const selected = screen.getByRole('button', { name: 'English, 中文' })
    await expect.element(selected).toHaveFocus()
    await selected.click()
    await expect.element(screen.getByRole('checkbox', { name: '中文' })).toBeChecked()
    await expect.element(screen.getByRole('checkbox', { name: 'English' })).toBeChecked()
    await userEvent.keyboard('{Escape}')
    const clear = screen.getByRole('button', { name: 'Clear English, 中文' })
    await clear.click()
    await expect.element(screen.getByRole('button', { name: 'Filter by Languages' })).toHaveFocus()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('languages'))
      .toBe(false)
  })

  it('filters real tag options, preserves multiple selections, and restores focus after clearing', async () => {
    const { onUrlUpdate, screen } = await renderFilters('?q=search&languages=ja')
    const trigger = screen.getByRole('combobox', { name: 'All Tags' })

    await trigger.click()
    const search = screen.getByRole('combobox', { name: 'Search Tags' })
    const option = (name: string) => screen.getByRole('option', { name })
    await expect.element(search).toHaveFocus()
    await search.fill('agent')
    await option('Agent').click()

    await expect.element(screen.getByRole('combobox', { name: 'Agent Tags' })).toBeVisible()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('tags'))
      .toBe('agent')
    await expect.element(option('Agent')).toHaveAttribute('aria-selected', 'true')

    await search.fill('search')
    await option('Search').click()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('tags'))
      .toBe('agent,search')
    await search.fill('')
    await expect.element(option('Agent')).toHaveAttribute('aria-selected', 'true')
    await expect.element(option('Search')).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{Escape}')
    const selected = screen.getByRole('combobox', { name: 'Agent, Search Tags' })
    await expect.element(selected).toHaveFocus()
    await selected.click()
    await expect.element(option('Agent')).toHaveAttribute('aria-selected', 'true')
    await expect.element(option('Search')).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{Escape}')
    await screen.getByRole('button', { name: 'Clear selected tags: Agent, Search' }).click()
    await expect.element(screen.getByRole('combobox', { name: 'All Tags' })).toHaveFocus()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.toString())
      .toBe('q=search&languages=ja')
  })
})
