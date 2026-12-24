import type { ComponentProps, ReactNode } from 'react'
import type { RouteHandle } from '@/app/route-handle'
import { act, render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { CloudAnalyticsLayoutBoundary } from '../cloud-analytics-layout-boundary'

vi.mock('@/app/components/base/script', () => ({
  Script: ({
    id,
    src,
    nonce,
    children,
  }: {
    id?: string
    src?: string
    nonce?: string
    children?: ReactNode
  }) => (
    <script
      data-id={id ?? ''}
      data-inline={typeof children === 'string' ? children : ''}
      data-nonce={nonce ?? ''}
      data-src={src ?? ''}
    />
  ),
}))

vi.mock('../console-analytics-runtime', () => ({
  ConsoleAnalyticsRuntime: () => <span data-testid="console-analytics-runtime" />,
}))

vi.mock('../web-app-analytics-runtime', () => ({
  WebAppAnalyticsRuntime: () => <span data-testid="web-app-analytics-runtime" />,
}))

function renderAt(url: string, props: ComponentProps<typeof CloudAnalyticsLayoutBoundary>) {
  const router = createMemoryRouter(
    [
      {
        element: <CloudAnalyticsLayoutBoundary {...props} />,
        children: [
          { path: '/agents', handle: { routeGroup: '(console)' } satisfies RouteHandle },
          { path: '/my-apps', handle: { routeGroup: '(end-user)' } satisfies RouteHandle },
          { path: '*', handle: { routeGroup: '(webapp)' } satisfies RouteHandle },
        ],
      },
    ],
    { initialEntries: [url] },
  )
  return {
    ...render(<RouterProvider router={router} />),
    navigate: (to: string) => act(() => router.navigate(to)),
  }
}

describe('CloudAnalyticsLayoutBoundary', () => {
  it('switches console scripts and analytics to the published WebApp runtime on navigation', async () => {
    const { container, navigate } = renderAt('/agents', {
      cookieYesSiteKey: 'site-key',
      nonce: 'test-nonce',
    })

    const scripts = Array.from(container.querySelectorAll('script'))
    const scriptIds = scripts.map(
      (script) => script.getAttribute('id') || script.getAttribute('data-id'),
    )
    expect(scriptIds).toEqual([
      'google-consent-defaults',
      'cookieyes',
      'google-analytics',
      'google-analytics-init',
    ])
    expect(container.querySelector('script[data-id="cookieyes"]')).toHaveAttribute(
      'data-src',
      'https://cdn-cookieyes.com/client_data/site-key/script.js',
    )
    expect(screen.getByTestId('console-analytics-runtime')).toBeInTheDocument()
    expect(screen.queryByTestId('web-app-analytics-runtime')).toBeNull()

    await navigate('/workflow/token')
    expect(
      Array.from(container.querySelectorAll('script')).map(
        (script) => script.getAttribute('id') || script.getAttribute('data-id'),
      ),
    ).toEqual(['cookieyes'])
    expect(screen.queryByTestId('console-analytics-runtime')).not.toBeInTheDocument()
    expect(screen.getByTestId('web-app-analytics-runtime')).toBeInTheDocument()
  })

  it('keeps console analytics off the consumer host and tracks Personal Apps through the Web App runtime', async () => {
    const { container, navigate } = renderAt('/agents', {
      cookieYesSiteKey: 'site-key',
      webAppOnly: true,
    })

    expect(container.querySelectorAll('script')).toHaveLength(0)
    expect(screen.queryByTestId('console-analytics-runtime')).not.toBeInTheDocument()

    await navigate('/my-apps')

    expect(container.querySelectorAll('script')).toHaveLength(1)
    expect(container.querySelector('script[data-id="cookieyes"]')).toBeInTheDocument()
    expect(screen.getByTestId('web-app-analytics-runtime')).toBeInTheDocument()
  })

  it.each(['chat', 'agent', 'completion', 'workflow', 'environment/chat', 'environment/workflow'])(
    'loads consumer consent after navigating from sign-in to %s',
    async (route) => {
      const { container, navigate } = renderAt('/webapp-signin', {
        cookieYesSiteKey: 'site-key',
        webAppOnly: true,
      })

      expect(container.querySelectorAll('script')).toHaveLength(0)
      expect(screen.queryByTestId('web-app-analytics-runtime')).not.toBeInTheDocument()

      await navigate(`/${route}/token`)

      expect(screen.getByTestId('web-app-analytics-runtime')).toBeInTheDocument()
    },
  )

  it.each(['chatbot/chat', 'webapp-signin/check-code', 'webapp-reset-password/set-password'])(
    'keeps both analytics runtimes off %s even on the Console host',
    (route) => {
      const { container } = renderAt(`/${route}`, { cookieYesSiteKey: 'site-key' })

      expect(container.querySelectorAll('script')).toHaveLength(0)
      expect(screen.queryByTestId('console-analytics-runtime')).not.toBeInTheDocument()
      expect(screen.queryByTestId('web-app-analytics-runtime')).not.toBeInTheDocument()
    },
  )

  it('keeps consumer consent and analytics out of framed published apps', () => {
    const { container } = renderAt('/chat/token', {
      cookieYesSiteKey: 'site-key',
      webAppOnly: true,
      isEmbedded: true,
    })

    expect(container.querySelectorAll('script')).toHaveLength(0)
    expect(screen.queryByTestId('web-app-analytics-runtime')).not.toBeInTheDocument()
  })
})
