import type { Snippet } from '@/types/snippet'
import { screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import ErrorBoundary from '@/app/components/base/error-boundary'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import SnippetEvaluationPage from '../snippet-evaluation-page'

const navigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const mockGetSnippet = vi.fn()

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')

  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.customizedSnippets.bySnippetId.get': (input) => mockGetSnippet(input),
    }),
  }
})

vi.mock('@/app/components/evaluation', () => ({
  default: ({ resourceId }: { resourceId: string }) => (
    <div data-testid="evaluation">{resourceId}</div>
  ),
}))

vi.mock('../components/snippet-layout', () => ({
  default: ({ children, section }: { children: React.ReactNode; section: string }) => (
    <div data-section={section}>{children}</div>
  ),
}))

const createSnippet = (overrides: Partial<Snippet> = {}): Snippet => ({
  id: 'snippet-1',
  name: 'Tone Rewriter',
  description: 'A snippet fixture.',
  type: 'node',
  version: 1,
  use_count: 19,
  graph: {},
  input_fields: [],
  tags: [],
  created_at: 1,
  created_by: null,
  updated_at: 1,
  updated_by: null,
  is_published: true,
  ...overrides,
})

describe('SnippetEvaluationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetSnippet.mockResolvedValue(createSnippet())
  })

  it('renders evaluation for a published snippet', async () => {
    renderWithConsoleQuery(<SnippetEvaluationPage snippetId="snippet-1" />, {
      features: { evaluation_enabled: true },
    })

    expect(await screen.findByTestId('evaluation')).toHaveTextContent('snippet-1')
    expect(mockGetSnippet).toHaveBeenCalledWith({ params: { snippet_id: 'snippet-1' } })
    expect(screen.getByTestId('evaluation').parentElement).toHaveAttribute(
      'data-section',
      'evaluation',
    )
  })

  it('renders evaluation for an unpublished snippet so it can preview the page', async () => {
    mockGetSnippet.mockResolvedValue(createSnippet({ is_published: false }))

    renderWithConsoleQuery(<SnippetEvaluationPage snippetId="snippet-1" />, {
      features: { evaluation_enabled: true },
    })

    expect(await screen.findByTestId('evaluation')).toHaveTextContent('snippet-1')
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('returns to the list when the snippet does not exist', async () => {
    mockGetSnippet.mockRejectedValue(
      createHttpError(new Response(null, { status: 404 }), { message: 'Not found' }),
    )
    renderWithConsoleQueryWithoutRouter(
      <MemoryRouter initialEntries={['/snippets/snippet-1/evaluation']}>
        <Routes>
          <Route
            path="/snippets/:snippetId/evaluation"
            element={<SnippetEvaluationPage snippetId="snippet-1" />}
          />
          <Route path="/snippets" element={<p>Snippet list</p>} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText('Snippet list')).toBeInTheDocument()
  })

  it('hands other failures to the page error boundary', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    mockGetSnippet.mockRejectedValue(
      createHttpError(new Response(null, { status: 500 }), { message: 'Unavailable' }),
    )
    renderWithConsoleQuery(
      <ErrorBoundary fallback={<p role="alert">Failed</p>}>
        <SnippetEvaluationPage snippetId="snippet-1" />
      </ErrorBoundary>,
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed')
  })
})
