import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createDeferred } from '@/test/deferred'
import { SystemFeaturesBootstrapBoundary } from '../bootstrap-boundary'

const mocks = vi.hoisted(() => ({
  query: vi.fn(),
}))

vi.mock('../client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../client')>()

  return {
    ...actual,
    systemFeaturesQueryOptions: () => ({
      ...actual.systemFeaturesQueryOptions(),
      queryFn: mocks.query,
      retryDelay: 0,
    }),
  }
})

function createQueryClient() {
  return new QueryClient()
}

function renderBoundary(children: ReactNode, queryClient = createQueryClient()) {
  render(
    <QueryClientProvider client={queryClient}>
      <SystemFeaturesBootstrapBoundary>{children}</SystemFeaturesBootstrapBoundary>
    </QueryClientProvider>,
  )

  return queryClient
}

describe('SystemFeaturesBootstrapBoundary', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders at once when the route loader already loaded the features', () => {
    const queryClient = createQueryClient()
    queryClient.setQueryData(
      consoleQuery.systemFeatures.get.queryKey(),
      createSystemFeaturesFixture(),
    )

    renderBoundary(<div>Application</div>, queryClient)

    expect(screen.getByText('Application')).toBeInTheDocument()
    expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
    expect(mocks.query).not.toHaveBeenCalled()
  })

  it('shows loading only until the features arrive', async () => {
    const deferred = createDeferred<ReturnType<typeof createSystemFeaturesFixture>>()
    mocks.query.mockReturnValue(deferred.promise)

    renderBoundary(<div>Application</div>)

    expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    expect(screen.queryByText('Application')).not.toBeInTheDocument()

    await act(async () => {
      deferred.resolve(createSystemFeaturesFixture())
    })

    expect(await screen.findByText('Application')).toBeInTheDocument()
    expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
  })

  it('names the page while the error is shown and allows a manual retry', async () => {
    const user = userEvent.setup()
    mocks.query.mockRejectedValue(new Error('system features unavailable'))

    renderBoundary(<div>Application</div>)

    const retryButton = await screen.findByRole('button', {
      name: 'common.errorBoundary.tryAgain',
    })
    expect(document.title).toBe('common.errorBoundary.title')

    mocks.query.mockResolvedValue(createSystemFeaturesFixture())
    await user.click(retryButton)

    expect(await screen.findByText('Application')).toBeInTheDocument()
    expect(document.title).toBe('')
  })
})
