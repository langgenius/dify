import type { CSPProviderProps } from '@langgenius/dify-ui/csp-provider'
import type { QueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import type { RouteHandle } from '../routes/handle'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
} from '@langgenius/dify-ui/password-field'
import { useFormatForDisplay } from '@tanstack/react-hotkeys'
import { act, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createTestQueryClient } from '@/test/query-client'
import { RootLayout } from '../routes/root'
import { resolveRootBranding } from '../routes/root-branding'

vi.mock('../components/base/analytics-consent/cloud-analytics', () => ({
  CloudAnalytics: () => null,
}))

let mockIsProd = false
const cspProviderPropsSpy = vi.fn()

vi.mock('@langgenius/dify-ui/csp-provider', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@langgenius/dify-ui/csp-provider')>()
  return {
    ...actual,
    CSPProvider: (props: CSPProviderProps) => {
      cspProviderPropsSpy({ nonce: props.nonce })
      return <actual.CSPProvider {...props} />
    },
  }
})

vi.mock('@/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config')>()
  return {
    ...actual,
    get IS_PROD() {
      return mockIsProd
    },
  }
})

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

describe('RootLayout and branding resolution (SPA)', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    cspProviderPropsSpy.mockClear()
    mockIsProd = false
    delete document.documentElement.dataset.appUnavailable
    delete document.documentElement.dataset.cspNonce
    queryClient = createTestQueryClient()
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, createSystemFeaturesFixture())
  })

  it.each([
    { production: false, runtimeNonce: 'dev-csp-nonce', expectedNonce: undefined },
    { production: true, runtimeNonce: 'prod-csp-nonce', expectedNonce: 'prod-csp-nonce' },
    { production: true, runtimeNonce: undefined, expectedNonce: undefined },
  ])(
    'passes the runtime CSP nonce to CSPProvider when production=$production and runtimeNonce=$runtimeNonce',
    ({ production, runtimeNonce, expectedNonce }) => {
      mockIsProd = production
      if (runtimeNonce) document.documentElement.dataset.cspNonce = runtimeNonce

      renderRootLayout('/', <main>Studio</main>)

      expect(cspProviderPropsSpy).toHaveBeenCalledWith({ nonce: expectedNonce })
    },
  )

  it('applies the production CSP nonce to inline style elements rendered by Dify UI components', () => {
    mockIsProd = true
    document.documentElement.dataset.cspNonce = 'prod-csp-nonce'

    renderRootLayout(
      '/',
      <PasswordField>
        <PasswordFieldGroup>
          <PasswordFieldInput aria-label="Password" autoComplete="current-password" />
        </PasswordFieldGroup>
      </PasswordField>,
    )

    const injectedStyle = Array.from(document.querySelectorAll<HTMLStyleElement>('style')).find(
      (style) => style.textContent?.includes('base-ui-hide-native-reveal'),
    )
    expect(injectedStyle).toBeDefined()
    expect(injectedStyle?.nonce || injectedStyle?.getAttribute('nonce')).toBe('prod-csp-nonce')
  })

  it('skips console bootstrap when rendering the terminal error document route', () => {
    renderRootLayout('/webapp-unavailable', <main>App unavailable</main>)

    expect(screen.getByRole('main')).toHaveTextContent('App unavailable')
  })

  it('uses optional System Features for branded application title', () => {
    expect(
      resolveRootBranding({
        branding: {
          application_title: 'Acme AI',
          enabled: true,
        },
      }),
    ).toMatchObject({
      applicationTitle: 'Acme AI',
    })
  })

  it('points the icons at the branding favicon when one is configured', () => {
    expect(
      resolveRootBranding({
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
    expect(resolveRootBranding({ branding: { enabled: false } })).toMatchObject({
      icons: { icon: '/favicon.ico' },
    })
    expect(
      resolveRootBranding({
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
                title: () => 'Studio',
              } satisfies RouteHandle,
            },
            {
              path: '/templates',
              element: <main>Templates</main>,
            },
            {
              path: '/account',
              element: <AccountPage />,
              handle: {
                title: () => 'Fallback Account',
              } satisfies RouteHandle,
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
