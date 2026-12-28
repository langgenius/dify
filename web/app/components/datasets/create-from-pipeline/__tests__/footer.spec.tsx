import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import Footer from '../footer'

const navigation = createTestNavigation({ url: '/datasets/create-from-pipeline' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const mocks = vi.hoisted(() => ({ importDSL: vi.fn() }))
vi.mock('@/app/components/workflow/plugin-dependency/hooks', () => ({
  usePluginDependencies: () => ({ handleCheckPluginDependencies: vi.fn(async () => true) }),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'rag.pipelines.byPipelineId.workflows.draft.get': () => ({ graph: { nodes: [], edges: [] } }),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'rag.pipelines.imports.post': mocks.importDSL,
    }),
  }
})
beforeEach(() => {
  navigation.navigate('?')
})

async function openImportDialog(user: ReturnType<typeof userEvent.setup>) {
  render(<Footer />)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'datasetPipeline.creation.importDSL' }))
  expect(await screen.findByRole('dialog', { name: 'app.importFromDSL' })).toBeInTheDocument()
}

async function cancelImportDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'app.newApp.Cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
}

it('opens the import form on the file tab by default and cancels without replacing the URL', async () => {
  const user = userEvent.setup()
  await openImportDialog(user)
  expect(screen.getByRole('tab', { name: 'app.importFromDSLFile' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await cancelImportDialog(user)
  expect(navigation.router.replace).not.toHaveBeenCalled()
})

it('opens the import form with remoteInstallUrl and clears the URL on cancel', async () => {
  const user = userEvent.setup()
  navigation.navigate('?remoteInstallUrl=https://example.com/documents.pipeline')
  await openImportDialog(user)
  expect(screen.getByRole('tab', { name: 'app.importFromDSLUrl' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  expect(screen.getByRole('textbox', { name: 'DSL URL' })).toHaveValue(
    'https://example.com/documents.pipeline',
  )
  await cancelImportDialog(user)
  expect(navigation.router.replace).toHaveBeenCalledWith('/datasets/create-from-pipeline')
})

it('invalidates the dataset list after a successful DSL import and opens the new pipeline', async () => {
  const user = userEvent.setup()
  navigation.navigate('?remoteInstallUrl=https://example.com/documents.pipeline')
  mocks.importDSL.mockResolvedValue({
    id: 'import-1',
    status: 'completed',
    dataset_id: 'dataset-1',
    pipeline_id: 'pipeline-1',
  })
  const { queryClient } = render(<Footer />, {
    queryClient: createConsoleQueryClient({ invalidation: createMutationInvalidation() }),
  })
  const listKey = consoleQuery.datasets.get.queryKey({ input: { query: { page: 1, limit: 20 } } })
  queryClient.setQueryData(listKey, { data: [], has_more: false, limit: 20, page: 1, total: 0 })
  await user.click(screen.getByRole('button', { name: 'datasetPipeline.creation.importDSL' }))
  await user.click(screen.getByRole('button', { name: 'app.newApp.import' }))
  await waitFor(() =>
    expect(navigation.router.push).toHaveBeenCalledWith('/datasets/dataset-1/pipeline'),
  )
  expect(mocks.importDSL).toHaveBeenCalledWith({
    body: { mode: 'yaml-url', yaml_url: 'https://example.com/documents.pipeline' },
  })
  expect(queryClient.getQueryState(listKey)?.isInvalidated).toBe(true)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})
