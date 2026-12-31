import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer } from '@/test/navigation'
import { RAGToolRecommendations } from '..'
import { BlockEnum } from '../../../types'
import { ViewType } from '../../types'

const renderWithConsoleQuery = createRouterTestRenderer(renderWithConsoleQueryWithoutRouter)

const moduleReady = vi.hoisted(() => {
  let resolve!: () => void
  const promise = new Promise<void>((done) => {
    resolve = done
  })
  return { promise, resolve }
})

// Delay delivery of the lazy list chunk while keeping the real list component.
vi.mock('../list', async (importOriginal) => {
  await moduleReady.promise
  return importOriginal<typeof import('../list')>()
})

vi.mock('@/context/language', () => ({
  useGetLanguage: () => 'zh_Hans',
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const { createToolProvider } = await import('../../__tests__/factories')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'rag.pipelines.recommendedPlugins.get': async () => ({
        installed_recommended_plugins: [
          createToolProvider({ label: { en_US: 'Chinese Provider', zh_Hans: '中文工具' } }),
        ],
        uninstalled_recommended_plugins: [],
      }),
    }),
  }
})

vi.mock('@/app/components/workflow/nodes/_base/components/use-mcp-tool-availability', () => ({
  useMCPToolAvailability: () => ({ allowed: true }),
}))

afterEach(() => {
  localStorage.removeItem('workflow_rag_recommendations_collapsed')
})

it('can collapse while recommendations load, then reopen and select an installed tool', async () => {
  const user = userEvent.setup()
  const onSelect = vi.fn()
  localStorage.setItem('workflow_rag_recommendations_collapsed', 'true')

  const { queryClient } = renderWithConsoleQuery(
    <RAGToolRecommendations viewType={ViewType.flat} onSelect={onSelect} onLoadMore={vi.fn()} />,
    { systemFeatures: { enable_marketplace: false } },
  )

  try {
    await waitFor(() => expect(queryClient.isFetching()).toBe(0))

    const toggle = screen.getByRole('button', { name: 'pipeline.ragToolSuggestions.title' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()

    await user.click(toggle)
    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
    expect(screen.queryByText('中文工具')).not.toBeInTheDocument()

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    await act(async () => {
      moduleReady.resolve()
      await vi.dynamicImportSettled()
    })
    expect(screen.queryByText('中文工具')).not.toBeInTheDocument()

    await user.click(toggle)
    await user.click(await screen.findByRole('button', { name: /中文工具/ }))
    await user.click(screen.getByRole('button', { name: 'Tool A' }))

    expect(onSelect).toHaveBeenCalledWith(
      BlockEnum.Tool,
      expect.objectContaining({ provider_id: 'provider-1', tool_name: 'tool-a' }),
    )
  } finally {
    moduleReady.resolve()
  }
})
