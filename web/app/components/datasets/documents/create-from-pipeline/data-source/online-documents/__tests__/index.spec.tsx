import type { DatasourceCredentialResponse } from '@dify/contracts/api/console/auth/types.gen'
import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { DataSourceNotionWorkspace } from '@/models/common'
import type { DataSourceNodeCompletedResponse, DataSourceNodeErrorResponse } from '@/types/pipeline'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { DatasourceType } from '@/models/pipeline'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient, renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import { createDataSourceStore, DataSourceContext } from '../../store'
import OnlineDocuments from '../index'
import { onlineDocumentsQueryOptions } from '../query'

const runNode = vi.hoisted(() => vi.fn())
const getCredentials = vi.hoisted(() => vi.fn())
vi.mock('@tanstack/react-virtual')
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'auth.plugin.datasource.byProviderId.get': getCredentials,
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'rag.pipelines.byPipelineId.workflows.draft.datasource.nodes.byNodeId.run.post': (
        input: unknown,
      ) => runNode('draft', input),
      'rag.pipelines.byPipelineId.workflows.published.datasource.nodes.byNodeId.run.post': (
        input: unknown,
      ) => runNode('published', input),
    }),
  }
})
vi.mock('@/context/dataset-detail', () => ({
  useDatasetDetailContextWithSelector: (
    select: (state: { dataset: { pipeline_id: string } }) => unknown,
  ) => select({ dataset: { pipeline_id: 'pipeline-123' } }),
}))
const onUrlUpdate = vi.fn()
const render = createNuqsTestRenderer(renderWithConsoleQuery, () => ({ onUrlUpdate }))
const nodeData: DataSourceNodeType = {
  type: BlockEnum.DataSource,
  title: 'Notion',
  desc: '',
  provider_type: DatasourceType.onlineDocument,
  plugin_id: 'plugin-123',
  provider_name: 'notion',
  datasource_name: 'notion',
  datasource_label: 'Notion',
  datasource_parameters: { workspace: { type: VarKindType.constant, value: 'workspace-1' } },
  datasource_configurations: {},
}
const documents: DataSourceNotionWorkspace[] = [
  {
    workspace_name: 'Workspace',
    workspace_id: 'workspace-1',
    workspace_icon: null,
    pages: [
      {
        page_id: 'report',
        page_name: 'Report',
        parent_id: 'root',
        type: 'page',
        page_icon: null,
        is_bound: false,
      },
      {
        page_id: 'notes',
        page_name: 'Notes',
        parent_id: 'root',
        type: 'page',
        page_icon: null,
        is_bound: false,
      },
    ],
  },
]
const credentials: DatasourceCredentialResponse[] = [
  {
    id: 'credential-1',
    name: 'First credential',
    avatar_url: '',
    type: 'oauth2',
    is_default: false,
    credential: {},
  },
  {
    id: 'credential-2',
    name: 'Second credential',
    avatar_url: '',
    type: 'oauth2',
    is_default: false,
    credential: {},
  },
]
const credentialsKey = consoleQuery.auth.plugin.datasource.byProviderId.get.queryKey({
  input: { params: { provider_id: 'plugin-123/notion' } },
})
function setup({
  cached = true,
  credential = 'credential-1',
  single = false,
  draft = false,
  seedCredentials = true,
} = {}) {
  const store = createDataSourceStore()
  store.setState({ currentCredentialId: credential })
  const queryClient = createConsoleQueryClient()
  if (cached)
    queryClient.setQueryData(
      onlineDocumentsQueryOptions({
        pipelineId: 'pipeline-123',
        nodeId: 'node-1',
        isInPipeline: draft,
        parameters: nodeData.datasource_parameters,
        credentialId: credential,
      }).queryKey,
      documents,
    )
  if (seedCredentials)
    queryClient.setQueryData(credentialsKey, { result: credential ? credentials : [] })
  const onCredentialChange = vi.fn((id: string) => store.getState().setCurrentCredentialId(id))
  render(
    <DataSourceContext value={store}>
      <OnlineDocuments
        nodeId="node-1"
        nodeData={nodeData}
        onCredentialChange={onCredentialChange}
        supportBatchUpload={!single}
        isInPipeline={draft}
      />
    </DataSourceContext>,
    { queryClient },
  )
  return { store, queryClient, onCredentialChange }
}
type RunResult = DataSourceNodeCompletedResponse | DataSourceNodeErrorResponse
const completed = (data: DataSourceNotionWorkspace[]): RunResult => ({
  event: 'datasource_completed',
  time_consuming: 1,
  data,
})
/** Answers the next run of the node with the events up to its result. */
function nextRun() {
  const result = createDeferred<RunResult>()
  runNode.mockImplementationOnce(async () =>
    (async function* () {
      yield { event: 'datasource_processing' }
      yield await result.promise
    })(),
  )
  return result
}
beforeEach(() => {
  vi.clearAllMocks()
  runNode.mockReturnValue(new Promise(() => {}))
  getCredentials.mockImplementation(() => new Promise(() => {}))
})

it.each([true, false])(
  'loads documents through the draft=%s route using resolved node parameters',
  async (draft) => {
    const run = nextRun()
    setup({ cached: false, draft })
    await waitFor(() => expect(runNode).toHaveBeenCalledOnce())
    expect(runNode.mock.lastCall).toEqual([
      draft ? 'draft' : 'published',
      {
        params: { pipeline_id: 'pipeline-123', node_id: 'node-1' },
        body: {
          inputs: { workspace: 'workspace-1' },
          credential_id: 'credential-1',
          datasource_type: DatasourceType.onlineDocument,
        },
      },
    ])
    await act(async () => run.resolve(completed(documents)))
    expect(await screen.findByRole('checkbox', { name: 'Report' })).toBeInTheDocument()
    expect(screen.queryByTestId('notion-page-preview-report') !== null).toBe(!draft)
  },
)

it('offers the configuration instead of loading when nothing is connected', async () => {
  const user = userEvent.setup()
  setup({ cached: false, credential: '' })
  expect(runNode).not.toHaveBeenCalled()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  await user.click(screen.getByText(/^datasetPipeline\.configurationTip/))
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall![0].searchParams.get('settings')).toBe('data-source'),
  )
})

it('says so when the credential gives access to no page', async () => {
  const run = nextRun()
  setup({ cached: false })
  expect(screen.getByRole('progressbar')).toBeInTheDocument()
  await act(async () => run.resolve(completed([])))
  expect(await screen.findByText('common.noData')).toBeInTheDocument()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
})

it('selects pages with their workspace and removes only the deselected page', async () => {
  const user = userEvent.setup()
  const { store } = setup()
  await user.click(screen.getByRole('checkbox', { name: 'Report' }))
  await user.click(screen.getByRole('checkbox', { name: 'Notes' }))
  expect(store.getState().selectedPagesId).toEqual(new Set(['report', 'notes']))
  expect(store.getState().onlineDocuments).toEqual(
    documents[0]!.pages.map((page) => ({ ...page, workspace_id: 'workspace-1' })),
  )
  await user.click(screen.getByRole('checkbox', { name: 'Report' }))
  expect(store.getState().onlineDocuments).toEqual([
    { ...documents[0]!.pages[1], workspace_id: 'workspace-1' },
  ])
  expect(screen.getByRole('checkbox', { name: 'Notes' })).toBeChecked()
})

it('replaces the selected page in single-upload mode', async () => {
  const user = userEvent.setup()
  const { store } = setup({ single: true })
  await user.click(screen.getByRole('radio', { name: 'Report' }))
  await user.click(screen.getByRole('radio', { name: 'Notes' }))
  expect(store.getState().selectedPagesId).toEqual(new Set(['notes']))
  expect(store.getState().onlineDocuments).toEqual([
    { ...documents[0]!.pages[1], workspace_id: 'workspace-1' },
  ])
  expect(screen.getByRole('radio', { name: 'Report' })).not.toBeChecked()
})

it('filters documents without losing selection and previews the chosen page', async () => {
  const user = userEvent.setup()
  const { store } = setup()
  await user.click(screen.getByRole('checkbox', { name: 'Report' }))
  await user.type(
    screen.getByPlaceholderText('common.dataSource.notion.selector.searchPages'),
    'Notes',
  )
  await waitFor(() =>
    expect(screen.queryByRole('checkbox', { name: 'Report' })).not.toBeInTheDocument(),
  )
  await user.click(screen.getByTestId('notion-page-preview-notes'))
  expect(store.getState().currentDocument).toEqual({
    ...documents[0]!.pages[1],
    workspace_id: 'workspace-1',
  })
  expect(store.getState().selectedPagesId).toEqual(new Set(['report']))
  await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
  expect(await screen.findByRole('checkbox', { name: 'Report' })).toBeChecked()
})

it('requests documents again with the credential selected in the header', async () => {
  const user = userEvent.setup()
  const { onCredentialChange } = setup()
  await waitFor(() => expect(runNode).toHaveBeenCalledOnce())
  await user.click(screen.getByRole('button', { name: /First credential/ }))
  await user.click(await screen.findByText('Second credential'))
  expect(onCredentialChange).toHaveBeenCalledExactlyOnceWith('credential-2')
  await waitFor(() => expect(runNode).toHaveBeenCalledTimes(2))
  expect(runNode.mock.lastCall![1]).toMatchObject({ body: { credential_id: 'credential-2' } })
})

it('shows why the node failed in place of the pages and recovers after a retry', async () => {
  const user = userEvent.setup()
  const failedRun = nextRun()
  setup({ cached: false })
  await act(async () =>
    failedRun.resolve({ event: 'datasource_error', error: 'Notion request failed' }),
  )
  expect(await screen.findByRole('alert')).toHaveTextContent('Notion request failed')
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()

  const run = nextRun()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  await act(async () => run.resolve(completed(documents)))
  expect(await screen.findByRole('checkbox', { name: 'Report' })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('explains a request that never reached the node', async () => {
  runNode.mockRejectedValueOnce(
    createHttpError(new Response(null, { status: 500 }), { message: 'Plugin daemon is down' }),
  )
  setup({ cached: false })
  expect(await screen.findByRole('alert')).toHaveTextContent('Plugin daemon is down')
})

it('keeps the listed pages below the error when reading them again fails', async () => {
  const run = nextRun()
  setup()
  expect(screen.getByRole('checkbox', { name: 'Report' })).toBeInTheDocument()
  await act(async () => run.resolve({ event: 'datasource_error', error: 'Credential expired' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Credential expired')
  expect(screen.getByRole('checkbox', { name: 'Report' })).toBeInTheDocument()
})

it('tells a failed credential request from having no credential', async () => {
  const user = userEvent.setup()
  getCredentials
    .mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 500 }), { message: 'Credentials unavailable' }),
    )
    .mockResolvedValueOnce({ result: [] })
  setup({ cached: false, credential: '', seedCredentials: false })
  expect(await screen.findByRole('alert')).toHaveTextContent('Credentials unavailable')
  expect(screen.queryByText(/^datasetPipeline\.configurationTip/)).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(await screen.findByText(/^datasetPipeline\.configurationTip/)).toBeInTheDocument()
})

it('does not report a failed credential refresh while the pages can still be read', async () => {
  getCredentials.mockRejectedValueOnce(new Error('offline'))
  const { queryClient } = setup()
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: credentialsKey })
  })
  expect(queryClient.getQueryState(credentialsKey)?.status).toBe('error')
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(screen.getByRole('checkbox', { name: 'Report' })).toBeInTheDocument()
})
