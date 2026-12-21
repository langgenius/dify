import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { onTestFinished } from 'vite-plus/test'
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

  it('matches both English and native language names, keeps selections across searches, and restores focus after clearing', async () => {
    const markFilter = vi.fn()
    const previousIsMarketplace = document.documentElement.dataset.isMarketplace
    const previousTracking = window.__marketplaceTracking__
    document.documentElement.dataset.isMarketplace = 'true'
    window.__marketplaceTracking__ = {
      track: vi.fn(),
      rememberReferrer: vi.fn(),
      markSearch: vi.fn(),
      flushSearch: vi.fn(),
      markFilter,
      flushFilter: vi.fn(),
    }
    onTestFinished(() => {
      if (previousIsMarketplace === undefined) {
        delete document.documentElement.dataset.isMarketplace
      } else {
        document.documentElement.dataset.isMarketplace = previousIsMarketplace
      }
      window.__marketplaceTracking__ = previousTracking
    })

    const { onUrlUpdate, screen } = await renderFilters()
    const trigger = screen.getByRole('combobox', { name: 'Filter by Languages', exact: true })

    await trigger.click()
    const search = screen.getByRole('searchbox', { name: 'Search language' })
    await expect.element(search).toHaveFocus()

    await search.fill('simplified chinese')
    const chinese = screen.getByRole('option', { name: '中文', exact: true })
    await expect.element(chinese).toBeVisible()
    await expect.element(screen.getByRole('option', { name: 'English' })).not.toBeInTheDocument()
    await chinese.click()

    await expect
      .element(screen.getByRole('combobox', { name: '中文 Filter by Languages', exact: true }))
      .toBeVisible()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('languages'))
      .toBe('zh-Hans')
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].options.shallow).toBe(false)
    expect(markFilter).toHaveBeenLastCalledWith({
      filter_type: 'language',
      selection_mode: 'multi',
      filter_value: 'zh-Hans',
      selected_values: ['zh-Hans'],
    })
    await expect.element(chinese).toHaveAttribute('aria-selected', 'true')

    await search.fill('日本語')
    const japanese = screen.getByRole('option', { name: '日本語', exact: true })
    await expect.element(japanese).toBeVisible()
    await japanese.click()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('languages'))
      .toBe('zh-Hans,ja')

    await search.fill('English')
    await screen.getByRole('option', { name: 'English', exact: true }).click()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('languages'))
      .toBe('zh-Hans,ja,en')

    await expect.element(chinese).toHaveAttribute('aria-selected', 'true')
    await expect.element(japanese).toHaveAttribute('aria-selected', 'true')
    await expect
      .element(screen.getByRole('option', { name: 'English', exact: true }))
      .toHaveAttribute('aria-selected', 'true')

    await search.fill('klingon')
    await expect.element(page.getByText('No data')).toBeVisible()
    await expect.element(page.getByRole('option')).not.toBeInTheDocument()

    await userEvent.keyboard('{Escape}')
    const selected = screen.getByRole('combobox', {
      name: 'English, 中文 +1 Filter by Languages',
      exact: true,
    })
    await expect.element(selected).toHaveFocus()

    await selected.click()
    await expect.element(search).toHaveValue('')
    await expect.element(chinese).toHaveAttribute('aria-selected', 'true')
    await expect.element(japanese).toHaveAttribute('aria-selected', 'true')
    await expect
      .element(screen.getByRole('option', { name: 'English', exact: true }))
      .toHaveAttribute('aria-selected', 'true')

    await userEvent.keyboard('{Escape}')
    const clear = screen.getByRole('button', { name: 'Clear English, 中文, 日本語' })
    await clear.click()
    await expect
      .element(screen.getByRole('combobox', { name: 'Filter by Languages', exact: true }))
      .toHaveFocus()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('languages'))
      .toBe(false)
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].options.shallow).toBe(false)
    expect(markFilter).toHaveBeenLastCalledWith({
      filter_type: 'language',
      selection_mode: 'multi',
      filter_value: 'zh-Hans',
      selected_values: [],
    })
  })

  it('filters real tag options, preserves multiple selections, and restores focus after clearing', async () => {
    const { onUrlUpdate, screen } = await renderFilters('?q=search&languages=ja')
    const trigger = screen.getByRole('button', { name: 'All Tags' })

    await trigger.click()
    const search = screen.getByRole('searchbox', { name: 'Search Tags' })
    await expect.element(search).toHaveFocus()
    await search.fill('agent')
    await screen.getByRole('checkbox', { name: 'Agent' }).click()

    await expect.element(screen.getByRole('button', { name: 'Agent' })).toBeVisible()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('tags'))
      .toBe('agent')
    await expect.element(screen.getByRole('checkbox', { name: 'Agent' })).toBeChecked()

    await search.fill('search')
    await screen.getByRole('checkbox', { name: 'Search' }).click()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('tags'))
      .toBe('agent,search')
    await search.fill('')
    await expect.element(screen.getByRole('checkbox', { name: 'Agent' })).toBeChecked()
    await expect.element(screen.getByRole('checkbox', { name: 'Search' })).toBeChecked()
    await userEvent.keyboard('{Escape}')
    const selected = screen.getByRole('button', { name: 'Agent, Search' })
    await expect.element(selected).toHaveFocus()
    await selected.click()
    await expect.element(screen.getByRole('checkbox', { name: 'Agent' })).toBeChecked()
    await expect.element(screen.getByRole('checkbox', { name: 'Search' })).toBeChecked()
    await userEvent.keyboard('{Escape}')
    await screen.getByRole('button', { name: 'Clear selected tags: Agent, Search' }).click()
    await expect.element(screen.getByRole('button', { name: 'All Tags' })).toHaveFocus()
    await expect
      .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.toString())
      .toBe('q=search&languages=ja')
  })
})
