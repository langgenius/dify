import type { QueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { useFormatForDisplay } from '@tanstack/react-hotkeys'
import { act, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createTestQueryClient } from '@/test/query-client'
import RootLayout from '../layout'
import { resolveRootMetadata } from '../root-metadata'

vi.mock('../components/base/analytics-consent/cloud-analytics', () => ({
  CloudAnalytics: () => null,
}))

let queryClient: QueryClient

vi.mock('../query-provider', async () => {
  const { QueryClientProvider } = await import('@tanstack/react-query')
  return {
    TanStackQueryProvider: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  }
})

const renderRootLayout = (url: string, page: ReactNode) =>
  render(
    <RouterProvider
      router={createMemoryRouter(
        [{ element: <RootLayout />, children: [{ path: '*', element: page }] }],
        { initialEntries: [url] },
      )}
    />,
  )

describe('RootLayout and metadata resolution (SPA)', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    delete document.documentElement.dataset.appUnavailable
    queryClient = createTestQueryClient()
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, createSystemFeaturesFixture())
  })

  it('skips console bootstrap when rendering the terminal error document route', () => {
    renderRootLayout('/webapp-unavailable', <main>App unavailable</main>)

    expect(screen.getByRole('main')).toHaveTextContent('App unavailable')
  })

  it('uses optional System Features for branded metadata', () => {
    expect(
      resolveRootMetadata({
        branding: {
          application_title: 'Acme AI',
          enabled: true,
        },
      }),
    ).toMatchObject({
      title: {
        default: 'Acme AI',
        template: '%s - Acme AI',
      },
    })
  })

  it('points the icons at the branding favicon when one is configured', () => {
    expect(
      resolveRootMetadata({
        branding: {
          application_title: 'Acme AI',
          enabled: true,
          favicon: 'https://cdn.example.com/brand.ico',
        },
      }),
    ).toMatchObject({
      icons: {
        icon: 'https://cdn.example.com/brand.ico',
        apple: 'https://cdn.example.com/brand.ico',
      },
    })
  })

  it('falls back to the static favicon without branding or when branding favicon is empty', () => {
    expect(resolveRootMetadata({ branding: { enabled: false } })).toMatchObject({
      icons: { icon: '/favicon.ico' },
    })
    expect(
      resolveRootMetadata({
        branding: { application_title: 'Acme AI', enabled: true, favicon: '' },
      }),
    ).toMatchObject({
      icons: { icon: '/favicon.ico' },
    })
  })

  it('leaves the title and icon alone until the brand is known', async () => {
    const { queryKey } = systemFeaturesQueryOptions()
    const features = createSystemFeaturesFixture()
    queryClient = createTestQueryClient()
    void queryClient.query({ queryKey, queryFn: () => new Promise<typeof features>(() => {}) })
    document.head.innerHTML = '<link rel="icon" href="data:," />'
    const getIcon = () => document.querySelector('link[rel="icon"]')?.getAttribute('href')

    renderRootLayout('/', <main>Studio</main>)
    await act(async () => {})

    expect(document.title).toBe('')
    expect(getIcon()).toBe('data:,')

    act(() => {
      queryClient.setQueryData(queryKey, {
        ...features,
        branding: {
          ...features.branding,
          enabled: true,
          application_title: 'Acme AI',
          favicon: 'https://cdn.example.com/brand.ico',
        },
      })
    })

    await waitFor(() => expect(document.title).toBe('Acme AI'))
    expect(getIcon()).toBe('https://cdn.example.com/brand.ico')
  })

  it.each([
    ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', '⌘ K'],
    ['Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Ctrl+K'],
    ['Mozilla/5.0 (X11; Linux x86_64)', 'Ctrl+K'],
  ])('provides the hotkey platform from user-agent %s as %s', (userAgent, expectedShortcut) => {
    function ShortcutProbe() {
      const formatForDisplay = useFormatForDisplay()
      return <kbd data-testid="shortcut">{formatForDisplay('Mod+K')}</kbd>
    }

    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(userAgent)
    renderRootLayout('/', <ShortcutProbe />)

    expect(screen.getByTestId('shortcut')).toHaveTextContent(expectedShortcut)
  })

  it('resets previous route titles on untitled routes while preserving active useDocumentTitle pages', async () => {
    function AccountPage() {
      useDocumentTitle('Account')
      return <main>Account</main>
    }

    const router = createMemoryRouter(
      [
        {
          element: <RootLayout />,
          children: [
            {
              path: '/apps',
              element: <main>Apps</main>,
              handle: {
                metadataModule: {
                  generateMetadata: () => ({ title: 'Studio' }),
                },
              },
            },
            {
              path: '/templates',
              element: <main>Templates</main>,
            },
            {
              path: '/account',
              element: <AccountPage />,
              handle: {
                metadataModule: {
                  generateMetadata: () => ({ title: 'Fallback Account' }),
                },
              },
            },
          ],
        },
      ],
      { initialEntries: ['/apps'] },
    )

    render(<RouterProvider router={router} />)

    await waitFor(() => {
      expect(document.title).toBe('Studio - Dify')
    })

    await act(async () => {
      await router.navigate('/templates')
    })

    await waitFor(() => {
      expect(document.title).toBe('Dify')
    })

    await act(async () => {
      await router.navigate('/account')
    })

    await waitFor(() => {
      expect(document.title).toBe('Account - Dify')
    })

    await act(async () => {
      await router.navigate('/templates')
    })

    await waitFor(() => {
      expect(document.title).toBe('Dify')
    })
  })
})
