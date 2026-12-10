import type { ReactNode } from 'react'
import { render, screen } from '@testing-library/react'
import { CloudAnalyticsLayoutBoundary } from '../cloud-analytics-layout-boundary'

const mockState = vi.hoisted(() => ({
  layoutSegments: ['(console)', 'agents'],
}))

vi.mock('@/next/navigation', () => ({
  useSelectedLayoutSegments: () => mockState.layoutSegments,
}))

vi.mock('@/next/script', () => ({
  default: ({
    id,
    strategy,
    src,
    nonce,
    children,
  }: {
    id?: string
    strategy?: string
    src?: string
    nonce?: string
    children?: ReactNode
  }) => (
    <script
      data-id={id ?? ''}
      data-inline={typeof children === 'string' ? children : ''}
      data-nonce={nonce ?? ''}
      data-src={src ?? ''}
      data-strategy={strategy ?? ''}
    />
  ),
}))

vi.mock('../console-analytics-runtime', () => ({
  ConsoleAnalyticsRuntime: () => <span data-testid="console-analytics-runtime" />,
}))

vi.mock('../web-app-analytics-runtime', () => ({
  WebAppAnalyticsRuntime: () => <span data-testid="web-app-analytics-runtime" />,
}))

describe('CloudAnalyticsLayoutBoundary', () => {
  beforeEach(() => {
    mockState.layoutSegments = ['(console)', 'agents']
  })

  it('switches console scripts and analytics to the published WebApp runtime on navigation', () => {
    const { container, rerender } = render(
      <CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" nonce="test-nonce" />,
    )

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
    expect(container.querySelector('script[data-id="cookieyes"]')).toHaveAttribute(
      'data-strategy',
      'beforeInteractive',
    )
    expect(screen.getByTestId('console-analytics-runtime')).toBeInTheDocument()
    expect(screen.queryByTestId('web-app-analytics-runtime')).toBeNull()

    mockState.layoutSegments = ['(webapp)', 'workflow', 'token']
    rerender(<CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" nonce="test-nonce" />)
    expect(
      Array.from(container.querySelectorAll('script')).map(
        (script) => script.getAttribute('id') || script.getAttribute('data-id'),
      ),
    ).toEqual(['cookieyes'])
    expect(container.querySelector('script[data-id="cookieyes"]')).toHaveAttribute(
      'data-strategy',
      'afterInteractive',
    )
    expect(screen.queryByTestId('console-analytics-runtime')).not.toBeInTheDocument()
    expect(screen.getByTestId('web-app-analytics-runtime')).toBeInTheDocument()
  })

  it('keeps console analytics off the consumer host and tracks Personal Apps through the Web App runtime', () => {
    const { container, rerender } = render(
      <CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" webAppOnly />,
    )

    expect(container.querySelectorAll('script')).toHaveLength(0)
    expect(screen.queryByTestId('console-analytics-runtime')).not.toBeInTheDocument()

    mockState.layoutSegments = ['(end-user)', 'my-apps']
    rerender(<CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" webAppOnly />)

    expect(container.querySelectorAll('script')).toHaveLength(1)
    expect(container.querySelector('script[data-id="cookieyes"]')).toBeInTheDocument()
    expect(screen.getByTestId('web-app-analytics-runtime')).toBeInTheDocument()
  })

  it.each(['chat', 'agent', 'completion', 'workflow', 'environment/chat', 'environment/workflow'])(
    'loads consumer consent after navigating from sign-in to %s',
    (route) => {
      mockState.layoutSegments = ['(webapp)', 'webapp-signin']
      const { container, rerender } = render(
        <CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" webAppOnly />,
      )

      expect(container.querySelectorAll('script')).toHaveLength(0)
      expect(screen.queryByTestId('web-app-analytics-runtime')).not.toBeInTheDocument()

      mockState.layoutSegments = ['(webapp)', ...route.split('/'), 'token']
      rerender(<CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" webAppOnly />)

      expect(container.querySelector('script[data-id="cookieyes"]')).toHaveAttribute(
        'data-strategy',
        'afterInteractive',
      )
      expect(screen.getByTestId('web-app-analytics-runtime')).toBeInTheDocument()
    },
  )

  it.each(['chatbot/chat', 'webapp-signin/check-code', 'webapp-reset-password/set-password'])(
    'keeps both analytics runtimes off %s even on the Console host',
    (route) => {
      mockState.layoutSegments = ['(webapp)', ...route.split('/')]
      const { container } = render(<CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" />)

      expect(container.querySelectorAll('script')).toHaveLength(0)
      expect(screen.queryByTestId('console-analytics-runtime')).not.toBeInTheDocument()
      expect(screen.queryByTestId('web-app-analytics-runtime')).not.toBeInTheDocument()
    },
  )

  it('keeps consumer consent and analytics out of framed published apps', () => {
    mockState.layoutSegments = ['(webapp)', 'chat', 'token']
    const { container } = render(
      <CloudAnalyticsLayoutBoundary cookieYesSiteKey="site-key" webAppOnly isEmbedded />,
    )

    expect(container.querySelectorAll('script')).toHaveLength(0)
    expect(screen.queryByTestId('web-app-analytics-runtime')).not.toBeInTheDocument()
  })
})
