import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { Plugin } from '@/app/components/plugins/types'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import pluginMessages from '@/i18n/locales/en-US/plugin.json'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { createPluginEntity } from '@/test/fixtures/plugin'
import { createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import EmbeddedMarketplaceSearch from '../embedded-marketplace-search'

vi.unmock('react-i18next')

// boundary: remote Marketplace documents stay local while preserving their real query parameters.
vi.mock('@/features/marketplace/links', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/marketplace/links')>()
  const toBlank = (url: string) =>
    `about:blank${new URL(url, 'https://marketplace.example.test').search}`
  return {
    ...actual,
    marketplaceLinks: {
      ...actual.marketplaceLinks,
      plugin: (...args: Parameters<typeof actual.marketplaceLinks.plugin>) =>
        toBlank(actual.marketplaceLinks.plugin(...args)),
      template: (...args: Parameters<typeof actual.marketplaceLinks.template>) =>
        toBlank(actual.marketplaceLinks.template(...args)),
    },
  }
})

const plugin = {
  type: 'plugin',
  org: 'langgenius',
  name: 'google-search',
  plugin_id: 'langgenius/google-search',
  latest_package_identifier: 'langgenius/google-search:1.0.0@test',
  label: { 'en-US': 'Google Search' },
  brief: { 'en-US': 'Search the web from your workflow.' },
  category: 'tool',
} as Plugin

const template = {
  id: 'template-1',
  template_name: 'Legal Research Agent',
  overview: 'Research legal questions with cited sources.',
  publisher_unique_handle: 'dify',
  usage_count: 120,
  categories: ['knowledge'],
  icon: '📄',
  icon_background: '#FFFFFF',
  icon_file_key: '',
} as MarketplaceTemplate

async function renderSearch(edition: 'CLOUD' | 'COMMUNITY' | 'ENTERPRISE' = 'CLOUD') {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { app, common, navigation, plugin: pluginMessages } },
  })
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({ hasMemory: true })
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: edition },
  })
  seedModelProviderQueries(queryClient)
  const { NavigationProvider } = createTestNavigation({ url: '/marketplace' })
  const screen = await render(
    <NavigationProvider>
      <ConsoleProvider>
        <I18nextProvider i18n={i18n}>
          <UrlState>
            <EmbeddedMarketplaceSearch />
          </UrlState>
        </I18nextProvider>
      </ConsoleProvider>
    </NavigationProvider>,
  )
  return { onUrlUpdate, screen }
}

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: { list: { installations: { ids: { post: () => ({ plugins: [] }) } } } },
      },
    },
  },
  marketplace: {
    searchAdvanced: () => ({ data: { plugins: [plugin], total: 1 } }),
    templateSearch: () => ({ data: { templates: [template], total: 1 } }),
  },
}))

describe('Embedded Marketplace search', () => {
  const advanceSearchDebounce = () => vi.advanceTimersByTimeAsync(300)

  beforeEach(async () => {
    await page.viewport(1000, 800)
    vi.clearAllMocks()
    onTestFinished(() => void vi.useRealTimers())
    vi.useFakeTimers({
      shouldAdvanceTime: true,
      toFake: ['setTimeout', 'clearTimeout'],
    })
  })

  it('opens both Cloud result dialogs, closes them, and leaves catalog filters untouched', async () => {
    const { onUrlUpdate, screen } = await renderSearch()
    const search = screen.getByRole('combobox', { name: 'Search plugins or templates' })

    await search.fill('search')
    await advanceSearchDebounce()
    await screen.getByRole('option', { name: /Google Search/ }).click()
    const pluginDialog = screen.getByRole('dialog', { name: /Google Search/ })
    await expect.element(pluginDialog).toBeVisible()
    await expect
      .element(screen.getByTitle(/^Google Search/))
      .toHaveAttribute('src', expect.stringContaining('installed=false'))
    await pluginDialog.getByRole('button', { name: 'Close' }).click()
    await expect.element(pluginDialog).not.toBeInTheDocument()

    await search.fill('legal')
    await advanceSearchDebounce()
    await screen.getByRole('option', { name: /Legal Research Agent/ }).click()
    const templateDialog = screen.getByRole('dialog', { name: /Legal Research Agent/ })
    await expect.element(templateDialog).toBeVisible()
    await templateDialog.getByRole('button', { name: 'Close' }).click()
    await expect.element(templateDialog).not.toBeInTheDocument()
    await expect.element(search).toHaveFocus()
    expect(onUrlUpdate).not.toHaveBeenCalled()
  })

  it('keeps showing a selected result until its closing animation has finished', async () => {
    vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
    onTestFinished(() => {
      vi.unstubAllGlobals()
    })
    await emulateReducedMotion(false)
    const { screen } = await renderSearch()
    await screen.getByRole('combobox', { name: 'Search plugins or templates' }).fill('search')
    await advanceSearchDebounce()
    await screen.getByRole('option', { name: /Google Search/ }).click()
    const dialog = screen.getByRole('dialog', { name: /Google Search/ })
    await expect.element(dialog).toBeVisible()
    const popup = dialog.element()
    await expect.poll(() => popup.getAnimations().length).toBe(0)
    const titlesWhileClosing: (string | undefined)[] = []
    popup.addEventListener('transitionstart', (event) => {
      if (event.target === popup && popup.hasAttribute('data-ending-style'))
        titlesWhileClosing.push(popup.querySelector('iframe')?.title)
    })

    await userEvent.keyboard('{Escape}')

    await expect.poll(() => titlesWhileClosing[0]).toMatch(/Google Search/)
    popup.getAnimations().forEach((animation) => animation.finish())
    await expect.element(dialog).not.toBeInTheDocument()
  })

  it('opens a plugin found by search as installed, once the lookup has answered', async () => {
    const lookup = createDeferred<{ plugins: ReturnType<typeof createPluginEntity>[] }>()
    fake.use({
      console: {
        workspaces: {
          current: { plugin: { list: { installations: { ids: { post: () => lookup.promise } } } } },
        },
      },
    })
    const { screen } = await renderSearch()
    await screen.getByRole('combobox', { name: 'Search plugins or templates' }).fill('search')
    await advanceSearchDebounce()
    await screen.getByRole('option', { name: /Google Search/ }).click()
    const dialog = screen.getByRole('dialog', { name: /Google Search/ })
    await expect.element(dialog.getByRole('button', { name: 'Close' })).toHaveFocus()
    await expect.element(screen.getByTitle(/^Google Search/)).not.toBeInTheDocument()

    lookup.resolve({ plugins: [createPluginEntity({ plugin_id: plugin.plugin_id })] })

    await expect
      .element(screen.getByTitle(/^Google Search/))
      .toHaveAttribute('src', expect.stringContaining('installed=true'))
  })

  it('uses native Enter submission to filter the catalog instead of opening a result', async () => {
    const { onUrlUpdate, screen } = await renderSearch()
    const search = screen.getByRole('combobox', { name: 'Search plugins or templates' })

    await search.fill('google')
    await advanceSearchDebounce()
    await expect.element(screen.getByRole('option', { name: /Google Search/ })).toBeVisible()
    await userEvent.keyboard('{Enter}')

    await expect.poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('q')).toBe('google')
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].options.shallow).toBe(false)
    await expect.element(search).toHaveValue('google')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  })

  it.each([
    ['COMMUNITY', 'plugin', 'Google Search'],
    ['ENTERPRISE', 'template', 'Legal Research Agent'],
  ] as const)(
    'opens a %s %s on the official site without changing the catalog',
    async (edition, kind, label) => {
      const open = vi.spyOn(window, 'open').mockReturnValue(null)
      fake.use({
        marketplace: {
          searchAdvanced: () => ({
            data: { plugins: kind === 'plugin' ? [plugin] : [], total: kind === 'plugin' ? 1 : 0 },
          }),
          templateSearch: () => ({
            data: {
              templates: kind === 'template' ? [template] : [],
              total: kind === 'template' ? 1 : 0,
            },
          }),
        },
      })
      const { onUrlUpdate, screen } = await renderSearch(edition)
      const search = screen.getByRole('combobox', { name: 'Search plugins or templates' })

      await search.fill('search')
      await advanceSearchDebounce()
      const option = screen.getByRole('option', { name: new RegExp(label) })
      await expect.element(option).toBeVisible()
      if (kind === 'plugin') await option.click()
      else {
        await userEvent.keyboard('{ArrowDown}')
        await userEvent.keyboard('{Enter}')
      }

      expect(open).toHaveBeenCalledOnce()
      const opened = new URL(String(open.mock.calls[0]![0]))
      expect(opened.origin).toBe('https://marketplace.dify.ai')
      expect(opened.pathname).toBe(
        kind === 'plugin' ? '/plugin/langgenius/google-search' : '/template/dify/template-1',
      )
      expect(opened.searchParams.get('source')).toBe(window.location.origin)
      await expect.element(search).toHaveValue('search')
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      expect(onUrlUpdate).not.toHaveBeenCalled()
    },
  )
})
