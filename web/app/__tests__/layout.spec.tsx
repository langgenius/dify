import type { DehydratedState } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { useFormatForDisplay } from '@tanstack/react-hotkeys'
import { dehydrate, QueryClient } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createTestNavigation } from '@/test/next-navigation'

const mocks = vi.hoisted(() => ({
  dehydrateSystemFeatures: vi.fn<() => DehydratedState>(() => ({ mutations: [], queries: [] })),
  getOptionalSystemFeatures: vi.fn(),
  getDatasetMap: vi.fn<() => Record<string, string>>(() => ({})),
  headers: vi.fn(async () => new Headers()),
}))

vi.mock('@/service/console/server', () => ({}))

vi.mock('@/features/system-features/server', () => ({
  dehydrateSystemFeatures: mocks.dehydrateSystemFeatures,
  getOptionalSystemFeatures: mocks.getOptionalSystemFeatures,
}))

vi.mock('@/env', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/env')>()

  return {
    ...actual,
    getDatasetMap: mocks.getDatasetMap,
  }
})

vi.mock('@/i18n/server', () => ({
  getLocaleOnServer: async () => 'en-US',
}))

vi.mock('@/next/headers', () => ({
  headers: mocks.headers,
}))

// boundary: renderToStaticMarkup cannot execute nested async Server Components.
vi.mock('../components/base/analytics-consent/cloud-analytics', () => ({
  CloudAnalytics: () => null,
}))
vi.mock('../components/provider/i18n-server', () => ({
  I18nServerProvider: ({ children }: { children: ReactNode }) => children,
}))

describe('Root layout System Features bootstrap', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getDatasetMap.mockReturnValue({})
    mocks.headers.mockResolvedValue(new Headers())
  })

  it.each([
    ['zh-CN,zh;q=0.9', 'zh-Hans', 'ltr'],
    ['ar-TN,ar;q=0.9', 'ar-TN', 'rtl'],
    ['fa-IR,fa;q=0.9', 'fa-IR', 'rtl'],
  ])(
    'renders the terminal error document in %s without console bootstrap',
    async (language, locale, direction) => {
      mocks.headers.mockResolvedValue(
        new Headers({
          'x-dify-pathname': '/webapp-unavailable',
          'accept-language': language,
        }),
      )
      const { default: RootLayout, generateMetadata } = await import('../layout')

      const html = renderToStaticMarkup(
        await RootLayout({ children: <main>App unavailable</main> }),
      )
      const document = new DOMParser().parseFromString(html, 'text/html')

      expect(document.documentElement.lang).toBe(locale)
      expect(document.documentElement.dir).toBe(direction)
      expect(document.body.querySelector('main')).toHaveTextContent('App unavailable')
      await expect(generateMetadata()).resolves.toEqual({ icons: { icon: '/favicon.ico' } })

      expect(mocks.getOptionalSystemFeatures).not.toHaveBeenCalled()
      expect(mocks.dehydrateSystemFeatures).not.toHaveBeenCalled()
    },
  )

  it('makes runtime configuration available on html before head scripts', async () => {
    const dataset = {
      'data-api-prefix': 'https://runtime.example.com/console/api',
      'data-enable-hitl-im': 'true',
    }
    mocks.getDatasetMap.mockReturnValue(dataset)
    mocks.headers.mockResolvedValue(new Headers({ 'x-dify-pathname': '/webapp-unavailable' }))
    const { default: RootLayout } = await import('../layout')
    const html = renderToStaticMarkup(await RootLayout({ children: <main>App unavailable</main> }))
    const document = new DOMParser().parseFromString(html, 'text/html')
    for (const [key, value] of Object.entries(dataset)) {
      expect(document.documentElement).toHaveAttribute(key, value)
      expect(document.body).not.toHaveAttribute(key)
    }
  })

  it('uses optional System Features for branded metadata', async () => {
    mocks.getOptionalSystemFeatures.mockResolvedValue({
      branding: {
        application_title: 'Acme AI',
        enabled: true,
      },
      deployment_edition: 'CLOUD',
    })
    const { generateMetadata } = await import('../layout')

    await expect(generateMetadata()).resolves.toMatchObject({
      title: {
        default: 'Acme AI',
        template: '%s - Acme AI',
      },
    })
  })

  it('points the icons at the branding favicon when one is configured', async () => {
    mocks.getOptionalSystemFeatures.mockResolvedValue({
      branding: {
        application_title: 'Acme AI',
        enabled: true,
        favicon: 'https://cdn.example.com/brand.ico',
      },
      deployment_edition: 'CLOUD',
    })
    const { generateMetadata } = await import('../layout')

    await expect(generateMetadata()).resolves.toMatchObject({
      icons: {
        icon: 'https://cdn.example.com/brand.ico',
        apple: 'https://cdn.example.com/brand.ico',
      },
    })
  })

  it('falls back to the static favicon without branding', async () => {
    mocks.getOptionalSystemFeatures.mockResolvedValue({
      branding: { enabled: false },
      deployment_edition: 'CLOUD',
    })
    const { generateMetadata } = await import('../layout')

    await expect(generateMetadata()).resolves.toMatchObject({
      icons: { icon: '/favicon.ico' },
    })
  })

  it('falls back to the static favicon when branding is enabled without one', async () => {
    mocks.getOptionalSystemFeatures.mockResolvedValue({
      branding: { application_title: 'Acme AI', enabled: true, favicon: '' },
      deployment_edition: 'CLOUD',
    })
    const { generateMetadata } = await import('../layout')

    await expect(generateMetadata()).resolves.toMatchObject({
      icons: { icon: '/favicon.ico' },
    })
  })

  it('uses default metadata when optional System Features are unavailable', async () => {
    mocks.getOptionalSystemFeatures.mockResolvedValue(undefined)
    const { generateMetadata } = await import('../layout')

    await expect(generateMetadata()).resolves.toMatchObject({
      title: {
        default: 'Dify',
        template: '%s - Dify',
      },
    })
  })

  it.each([
    ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', '⌘ K'],
    ['Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Ctrl+K'],
    ['Mozilla/5.0 (X11; Linux x86_64)', 'Ctrl+K'],
  ])(
    'provides the SSR hotkey platform from user-agent %s as %s',
    async (userAgent, expectedShortcut) => {
      const consoleWarn = vi.spyOn(console, 'warn').mockImplementation(() => {})
      const queryClient = new QueryClient()
      queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, createSystemFeaturesFixture())
      mocks.dehydrateSystemFeatures.mockReturnValue(dehydrate(queryClient))
      mocks.headers.mockResolvedValue(new Headers({ 'user-agent': userAgent }))

      function ShortcutProbe() {
        const formatForDisplay = useFormatForDisplay()
        return <kbd data-testid="shortcut">{formatForDisplay('Mod+K')}</kbd>
      }

      const { NavigationProvider } = createTestNavigation({ url: '/' })
      const { default: RootLayout } = await import('../layout')
      const layoutElement = await RootLayout({ children: <ShortcutProbe /> })
      const html = renderToStaticMarkup(<NavigationProvider>{layoutElement}</NavigationProvider>)
      const document = new DOMParser().parseFromString(html, 'text/html')

      expect(document.querySelector('[data-testid="shortcut"]')).toHaveTextContent(expectedShortcut)
      expect(consoleWarn).not.toHaveBeenCalled()
      consoleWarn.mockRestore()
      queryClient.clear()
    },
  )
})
