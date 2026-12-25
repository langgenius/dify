import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { Component, Suspense } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { Component as KnowledgeSpaceGateLayout } from '../knowledge-space-gate-layout'

const mocks = vi.hoisted(() => ({
  getFeatures: vi.fn(),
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
          <MemoryRouter initialEntries={['/datasets/new/create']}>
            <Routes>
              <Route path="/datasets" element={<div>Datasets list</div>} />
              <Route path="/datasets/new" element={<KnowledgeSpaceGateLayout />}>
                <Route path="create" element={children} />
              </Route>
            </Routes>
          </MemoryRouter>
        </Suspense>
      </TestErrorBoundary>
    </QueryClientProvider>,
  )
}

describe('KnowledgeSpaceGateLayout', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getFeatures.mockResolvedValue({ enable_knowledge_fs: true })
  })

  it('renders new knowledge routes when KnowledgeFS is enabled', async () => {
    renderLayout(<div>New knowledge content</div>)

    expect(await screen.findByText('New knowledge content')).toBeInTheDocument()
    expect(mocks.getFeatures).toHaveBeenCalledOnce()
  })

  it('redirects to datasets when KnowledgeFS is disabled', async () => {
    mocks.getFeatures.mockResolvedValue({ enable_knowledge_fs: false })
    renderLayout(<div>New knowledge content</div>)

    expect(await screen.findByText('Datasets list')).toBeInTheDocument()
    expect(screen.queryByText('New knowledge content')).not.toBeInTheDocument()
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
    } finally {
      consoleErrorSpy.mockRestore()
    }
  })
})
