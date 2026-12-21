import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { Component, Suspense } from 'react'
import Layout from '../layout'

const mocks = vi.hoisted(() => ({
  getFeatures: vi.fn(),
  redirect: vi.fn((_href: string) => {
    throw new Error('NEXT_REDIRECT')
  }),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'features.get': mocks.getFeatures,
    }),
  }
})

vi.mock('@/next/navigation', () => ({
  redirect: (href: string) => mocks.redirect(href),
}))

class TestErrorBoundary extends Component<
  { onError: (error: unknown) => void; children: ReactNode },
  { hasError: boolean }
> {
  override state = { hasError: false }

  static getDerivedStateFromError() {
    return { hasError: true }
  }

  override componentDidCatch(error: unknown) {
    this.props.onError(error)
  }

  override render() {
    return this.state.hasError ? null : this.props.children
  }
}

function renderLayout(children: ReactNode, onError = (_error: unknown) => {}) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <TestErrorBoundary onError={onError}>
        <Suspense fallback={<div>Loading features</div>}>
          <Layout>{children}</Layout>
        </Suspense>
      </TestErrorBoundary>
    </QueryClientProvider>,
  )
}

describe('NewKnowledgeLayout', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getFeatures.mockResolvedValue({ enable_knowledge_fs: true })
  })

  it('renders new knowledge routes when KnowledgeFS is enabled', async () => {
    renderLayout(<div>New knowledge content</div>)

    expect(await screen.findByText('New knowledge content')).toBeInTheDocument()
    expect(mocks.getFeatures).toHaveBeenCalledOnce()
    expect(mocks.redirect).not.toHaveBeenCalled()
  })

  it('redirects to datasets when KnowledgeFS is disabled', async () => {
    const onError = vi.fn()
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    mocks.getFeatures.mockResolvedValue({ enable_knowledge_fs: false })

    try {
      renderLayout(<div>New knowledge content</div>, onError)

      await waitFor(() => {
        expect(mocks.redirect).toHaveBeenCalledWith('/datasets')
        expect(onError).toHaveBeenCalledWith(expect.objectContaining({ message: 'NEXT_REDIRECT' }))
      })
    } finally {
      consoleErrorSpy.mockRestore()
    }
  })

  it('preserves KnowledgeFS availability failures', async () => {
    const error = new Error('KnowledgeFS availability unavailable')
    const onError = vi.fn()
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    mocks.getFeatures.mockRejectedValue(error)

    try {
      renderLayout(<div>New knowledge content</div>, onError)

      await waitFor(() => {
        expect(onError).toHaveBeenCalledWith(error)
      })
      expect(mocks.redirect).not.toHaveBeenCalled()
    } finally {
      consoleErrorSpy.mockRestore()
    }
  })
})
