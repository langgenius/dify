import type { Collection } from '../../types'
import {
  zApiProviderDetailResponse,
  zToolApiEntity,
  zWorkflowToolDetailResponse,
} from '@dify/contracts/api/console/workspaces/zod.gen'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { createDeferred } from '@/test/deferred'
import { selectToolProvider } from '../../utils/query-select'
import ProviderDetail from '../detail'

const api = vi.hoisted(() => ({
  builtinTools:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.builtin.byProvider.tools.get
    >(),
  customTools:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.tools.get
    >(),
  customDetail:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.get.get
    >(),
  customUpdate:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.update.post
    >(),
  customRemove:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.delete.post
    >(),
  workflowDetail:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.workflow.get.get
    >(),
  workflowUpdate:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.workflow.update.post
    >(),
  workflowRemove:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.workflow.delete.post
    >(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.toolProvider.api.delete.post': api.customRemove,
      'workspaces.current.toolProvider.workflow.delete.post': api.workflowRemove,
      'workspaces.current.toolProvider.api.update.post': api.customUpdate,
      'workspaces.current.toolProvider.workflow.update.post': api.workflowUpdate,
      'workspaces.current.toolProvider.builtin.byProvider.tools.get': api.builtinTools,
      'workspaces.current.toolProvider.api.tools.get': api.customTools,
      'workspaces.current.toolProvider.api.get.get': api.customDetail,
      'workspaces.current.toolProvider.workflow.get.get': api.workflowDetail,
    }),
  }
})

const tool = zToolApiEntity.parse({
  name: 'search',
  author: 'Team',
  label: { en_US: 'Search' },
  description: { en_US: 'Search documents' },
  parameters: [
    {
      name: 'query',
      type: 'string',
      form: 'llm',
      required: true,
      label: { en_US: 'Query' },
      llm_description: 'Search query',
    },
  ],
})
const schema = JSON.stringify({
  openapi: '3.0.0',
  info: { title: 'Search', version: '1.0.0' },
  servers: [{ url: 'https://search.example.com' }],
  paths: {},
})
const customDetail = zApiProviderDetailResponse.parse({
  credentials: { auth_type: 'none' },
  icon: { content: '🔧', background: '#fff' },
  schema,
  schema_type: 'openapi',
  tools: [],
  labels: ['search'],
})
const workflowDetail = zWorkflowToolDetailResponse.parse({
  workflow_app_id: 'workflow-app',
  workflow_tool_id: 'workflow-id',
  name: 'search_workflow',
  label: 'Workflow Tool',
  description: 'Run search workflow',
  icon: { content: '🔧', background: '#fff' },
  synced: true,
  parameters: [{ name: 'query', description: 'Search query', form: 'llm' }],
  tool,
})
const builtin = selectToolProvider(
  createToolProviderFixture({
    id: 'time',
    name: 'time',
    label: { en_US: 'Time' },
    is_team_authorization: true,
    allow_delete: false,
  }),
)
const custom = selectToolProvider(
  createToolProviderFixture({
    id: 'api-id',
    name: 'Search API',
    type: 'api',
    label: { en_US: 'Search API' },
    author: 'Custom Author',
    labels: ['search'],
  }),
)
const workflow = selectToolProvider(
  createToolProviderFixture({
    id: 'workflow-id',
    name: 'search_workflow',
    type: 'workflow',
    label: { en_US: 'Workflow Tool' },
    author: 'Workflow Author',
  }),
)

const customCatalogKey = consoleQuery.workspaces.current.tools.api.get.queryKey()
const workflowCatalogKey = consoleQuery.workspaces.current.tools.workflow.get.queryKey()

const renderDetail = (collection: Collection, permissions = ['tool.manage']) => {
  // The app's client refreshes the tool-provider reads after a successful write.
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  queryClient.setQueryData(customCatalogKey, [])
  queryClient.setQueryData(workflowCatalogKey, [])
  const onHide = vi.fn()
  const { rerender } = renderWithConsoleQuery(
    <ProviderDetail collection={collection} onHide={onHide} />,
    { queryClient, workspacePermissionKeys: permissions },
  )
  return {
    onHide,
    queryClient,
    select: (next: Collection) => rerender(<ProviderDetail collection={next} onHide={onHide} />),
  }
}

const workflowActionsKey = consoleQuery.workspaces.current.toolProvider.workflow.tools.get.queryKey(
  { input: { query: { workflow_tool_id: 'workflow-id' } } },
)

beforeEach(() => {
  api.builtinTools.mockReset().mockResolvedValue([tool])
  api.customTools.mockReset().mockResolvedValue([tool])
  api.customDetail.mockReset().mockResolvedValue(customDetail)
  api.customUpdate.mockReset().mockResolvedValue({ result: 'success' })
  api.customRemove.mockReset().mockResolvedValue({ result: 'success' })
  api.workflowDetail.mockReset().mockResolvedValue(workflowDetail)
  api.workflowUpdate.mockReset().mockResolvedValue({ result: 'success' })
  api.workflowRemove.mockReset().mockResolvedValue({ result: 'success' })
})
afterEach(async () => {
  await act(async () => cleanup())
})

it('names the drawer after the provider', () => {
  renderDetail(builtin)
  expect(screen.getByRole('dialog', { name: 'Time' })).toBeInTheDocument()
})

it('shows builtin actions when their request completes without offering unnecessary authorization', async () => {
  const response = createDeferred<Awaited<ReturnType<typeof api.builtinTools>>>()
  api.builtinTools.mockReturnValue(response.promise)
  renderDetail(builtin)
  expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
  await act(async () => response.resolve([tool]))
  expect(await screen.findByRole('button', { name: 'Search' })).toHaveTextContent(
    'Search documents',
  )
  expect(api.builtinTools).toHaveBeenCalledWith({ params: { provider: 'time' } })
  expect(
    screen.queryByRole('button', { name: /tools.auth.(authorized|unauthorized)/ }),
  ).not.toBeInTheDocument()
})

const unavailable = () =>
  createHttpError({ status: 503, statusText: '', headers: new Headers() }, { message: 'Down' })

it('offers to retry a failed action list instead of reporting no actions', async () => {
  const user = userEvent.setup()
  api.builtinTools.mockRejectedValueOnce(unavailable())
  renderDetail(builtin)
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(screen.queryByText(/plugin.detailPanel.actionNum/)).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(await screen.findByRole('button', { name: 'Search' })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('does not show the actions of the previous provider while the next one loads or fails', async () => {
  const { select } = renderDetail(custom)
  expect(await screen.findByRole('button', { name: 'Search' })).toBeInTheDocument()
  const response = createDeferred<Awaited<ReturnType<typeof api.customTools>>>()
  api.customTools.mockReturnValueOnce(response.promise)
  select({ ...custom, id: 'other-id', name: 'Other API' })
  expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
  await act(async () => response.reject(unavailable()))
  expect(await screen.findByRole('alert')).toBeInTheDocument()
  expect(api.customTools).toHaveBeenLastCalledWith({ query: { provider: 'Other API' } })
  expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
})

it('keeps the actions on screen while a renamed provider reloads', async () => {
  const { select } = renderDetail(custom)
  expect(await screen.findByRole('button', { name: 'Search' })).toBeInTheDocument()
  const reload = createDeferred<Awaited<ReturnType<typeof api.customTools>>>()
  api.customTools.mockReturnValueOnce(reload.promise)
  select({ ...custom, name: 'Renamed API' })
  await waitFor(() =>
    expect(api.customTools).toHaveBeenLastCalledWith({ query: { provider: 'Renamed API' } }),
  )
  expect(screen.getByRole('button', { name: 'Search' })).toBeInTheDocument()
  await act(async () => reload.resolve([{ ...tool, label: { en_US: 'Lookup' } }]))
  expect(await screen.findByRole('button', { name: 'Lookup' })).toBeInTheDocument()
})

it('reuses the loaded actions when a provider is opened again', async () => {
  const { select } = renderDetail(custom)
  expect(await screen.findByRole('button', { name: 'Search' })).toBeInTheDocument()
  select(builtin)
  await waitFor(() => expect(api.builtinTools).toHaveBeenCalledOnce())
  select(custom)
  expect(await screen.findByRole('button', { name: 'Search' })).toBeInTheDocument()
  expect(api.customTools).toHaveBeenCalledOnce()
})

it('lets a read-only user inspect custom tools without fetching editable credentials', async () => {
  renderDetail(custom, [])
  expect(await screen.findByRole('button', { name: 'Search' })).toBeInTheDocument()
  expect(screen.getByText('tools.author Custom Author')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'tools.createTool.editAction' })).toBeDisabled()
  expect(api.customTools).toHaveBeenCalledWith({ query: { provider: 'Search API' } })
  expect(api.customDetail).not.toHaveBeenCalled()
})

it('lets a read-only user inspect workflow inputs and open the owning app in Studio', async () => {
  renderDetail(workflow, [])
  expect(await screen.findByRole('link', { name: 'tools.openInStudio' })).toHaveAttribute(
    'href',
    '/app/workflow-app/workflow',
  )
  expect(screen.getByText('tools.author Workflow Author')).toBeInTheDocument()
  expect(screen.getByText('query')).toBeInTheDocument()
  expect(screen.getByText('Search query')).toBeInTheDocument()
  expect(screen.getByText('tools.createTool.toolInput.required')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'tools.createTool.editAction' })).toBeDisabled()
})

it('reopens the custom tool editor with the saved labels before the catalog refreshes', async () => {
  const user = userEvent.setup()
  const { queryClient } = renderDetail(custom)
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const editor = await screen.findByRole('dialog', { name: 'tools.createTool.editTitle' })
  const tagsTrigger = await within(editor).findByRole('combobox', {
    name: 'tools.createTool.toolInput.label',
  })
  expect(tagsTrigger).toHaveTextContent('pluginTags.tags.search')
  await user.click(tagsTrigger)
  await user.click(await screen.findByRole('option', { name: 'pluginTags.tags.search' }))
  await user.click(screen.getByRole('option', { name: 'pluginTags.tags.productivity' }))
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())
  api.customDetail.mockResolvedValue({ ...customDetail, labels: ['productivity'] })
  await user.click(within(editor).getByRole('button', { name: 'common.operation.save' }))
  await waitFor(() =>
    expect(api.customUpdate).toHaveBeenCalledWith({
      body: expect.objectContaining({
        provider: 'Search API',
        original_provider: 'Search API',
        labels: ['productivity'],
        schema,
        schema_type: 'openapi',
        credentials: { auth_type: 'none' },
      }),
    }),
  )
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'tools.createTool.editTitle' }),
    ).not.toBeInTheDocument(),
  )
  expect(queryClient.getQueryState(customCatalogKey)?.isInvalidated).toBe(true)
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const reopened = await screen.findByRole('dialog', { name: 'tools.createTool.editTitle' })
  expect(
    await within(reopened).findByRole('combobox', { name: 'tools.createTool.toolInput.label' }),
  ).toHaveTextContent('pluginTags.tags.productivity')
})

it('refreshes the cached custom tool actions after its schema is saved', async () => {
  const user = userEvent.setup()
  renderDetail(custom)
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const editor = await screen.findByRole('dialog', { name: 'tools.createTool.editTitle' })
  const reads = api.customTools.mock.calls.length
  await user.click(await within(editor).findByRole('button', { name: 'common.operation.save' }))
  await waitFor(() => expect(api.customUpdate).toHaveBeenCalledOnce())
  await waitFor(() => expect(api.customTools).toHaveBeenCalledTimes(reads + 1))
})

it.each([
  { collection: custom, title: 'tools.createTool.editTitle', name: 'Search API' },
  { collection: workflow, title: 'navigation.common.workflowAsTool', name: 'Workflow Tool' },
])('discards an unfinished edit of $name when cancelled', async ({ collection, title, name }) => {
  const user = userEvent.setup()
  renderDetail(collection)
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  let editor = await screen.findByRole('dialog', { name: title })
  await user.clear(await within(editor).findByRole('textbox', { name: /^tools.createTool.name\b/ }))
  await user.type(
    within(editor).getByRole('textbox', { name: /^tools.createTool.name\b/ }),
    'Unsaved',
  )
  await user.click(within(editor).getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog', { name: title })).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: 'tools.createTool.editAction' }))
  editor = await screen.findByRole('dialog', { name: title })
  expect(
    await within(editor).findByRole('textbox', { name: /^tools.createTool.name\b/ }),
  ).toHaveValue(name)
  expect(api.customUpdate).not.toHaveBeenCalled()
  expect(api.workflowUpdate).not.toHaveBeenCalled()
})

it('updates a workflow tool only after confirmation and reloads the saved configuration', async () => {
  const user = userEvent.setup()
  const { queryClient } = renderDetail(workflow)
  queryClient.setQueryData(workflowActionsKey, [])
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const editor = await screen.findByRole('dialog', { name: 'navigation.common.workflowAsTool' })
  expect(
    within(await within(editor).findByRole('row', { name: /query/ })).getByRole('textbox'),
  ).toHaveValue('Search query')
  await user.clear(within(editor).getByRole('textbox', { name: /^tools.createTool.name\b/ }))
  await user.type(
    within(editor).getByRole('textbox', { name: /^tools.createTool.name\b/ }),
    'Renamed Workflow',
  )
  await user.click(within(editor).getByRole('button', { name: 'common.operation.save' }))
  const confirm = await screen.findByRole('dialog', { name: 'tools.createTool.confirmTitle' })
  expect(api.workflowUpdate).not.toHaveBeenCalled()
  api.workflowDetail.mockResolvedValue({ ...workflowDetail, label: 'Renamed Workflow' })
  await user.click(within(confirm).getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() =>
    expect(api.workflowUpdate).toHaveBeenCalledWith({
      body: expect.objectContaining({
        workflow_tool_id: 'workflow-id',
        name: 'search_workflow',
        label: 'Renamed Workflow',
        parameters: [{ name: 'query', description: 'Search query', form: 'llm' }],
      }),
    }),
  )
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'navigation.common.workflowAsTool' }),
    ).not.toBeInTheDocument(),
  )
  expect(queryClient.getQueryState(workflowCatalogKey)?.isInvalidated).toBe(true)
  expect(queryClient.getQueryState(workflowActionsKey)?.isInvalidated).toBe(true)
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const reopened = await screen.findByRole('dialog', { name: 'navigation.common.workflowAsTool' })
  expect(
    await within(reopened).findByRole('textbox', { name: /^tools.createTool.name\b/ }),
  ).toHaveValue('Renamed Workflow')
})

it.each([
  {
    collection: custom,
    title: 'tools.createTool.editTitle',
    kind: 'custom',
    catalogKey: customCatalogKey,
    getRemoveApi: () => api.customRemove,
    getOtherApi: () => api.workflowRemove,
    expectedPayload: { body: { provider: 'Search API' } },
  },
  {
    collection: workflow,
    title: 'navigation.common.workflowAsTool',
    kind: 'workflow',
    catalogKey: workflowCatalogKey,
    getRemoveApi: () => api.workflowRemove,
    getOtherApi: () => api.customRemove,
    expectedPayload: { body: { workflow_tool_id: 'workflow-id' } },
  },
])(
  'confirms deletion of a $kind tool, closes its detail and refreshes the catalog',
  async ({ collection, title, catalogKey, getRemoveApi, getOtherApi, expectedPayload }) => {
    const user = userEvent.setup()
    const { onHide, queryClient } = renderDetail(collection)
    await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
    const editor = await screen.findByRole('dialog', { name: title })
    await user.click(await within(editor).findByRole('button', { name: 'common.operation.delete' }))
    let confirm = await screen.findByRole('alertdialog', {
      name: 'tools.createTool.deleteToolConfirmTitle',
    })
    await user.click(within(confirm).getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(api.customRemove).not.toHaveBeenCalled()
    expect(api.workflowRemove).not.toHaveBeenCalled()
    await user.click(within(editor).getByRole('button', { name: 'common.operation.delete' }))
    confirm = await screen.findByRole('alertdialog', {
      name: 'tools.createTool.deleteToolConfirmTitle',
    })
    await user.click(within(confirm).getByRole('button', { name: 'common.operation.confirm' }))
    await waitFor(() => expect(onHide).toHaveBeenCalledOnce())
    await waitFor(() => expect(queryClient.getQueryState(catalogKey)?.isInvalidated).toBe(true))
    expect(getRemoveApi()).toHaveBeenCalledWith(expectedPayload)
    expect(getOtherApi()).not.toHaveBeenCalled()
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: title })).not.toBeInTheDocument(),
    )
  },
)

it('opens an action with read-only parameter details and returns to its provider', async () => {
  const user = userEvent.setup()
  api.builtinTools.mockResolvedValue([
    zToolApiEntity.parse({
      ...tool,
      parameters: [
        ...tool.parameters!,
        {
          name: 'limit',
          label: { en_US: 'Limit' },
          type: 'number',
          form: 'form',
          human_description: { en_US: 'Maximum result count' },
          required: true,
        },
      ],
    }),
  ])
  renderDetail(builtin)
  await user.click(await screen.findByRole('button', { name: 'Search' }))
  const action = await screen.findByRole('dialog', { name: 'Search' })
  expect(within(action).getByText('Query')).toBeInTheDocument()
  await user.click(within(action).getByRole('tab', { name: 'tools.setBuiltInTools.setting' }))
  expect(within(action).getByText('Limit')).toBeInTheDocument()
  expect(within(action).getByText('Maximum result count')).toBeInTheDocument()
  expect(within(action).queryByRole('spinbutton')).not.toBeInTheDocument()
  expect(
    within(action).queryByRole('button', { name: 'common.operation.save' }),
  ).not.toBeInTheDocument()
  await user.click(
    within(action).getByRole('button', { name: 'plugin.detailPanel.operation.back' }),
  )
  await waitFor(() =>
    expect(screen.queryByRole('dialog', { name: 'Search' })).not.toBeInTheDocument(),
  )
  expect(screen.getByRole('button', { name: 'Search' })).toBeInTheDocument()
})

it('does not open the custom tool form until its provider loads', async () => {
  const user = userEvent.setup()
  api.customDetail.mockRejectedValueOnce(unavailable())
  renderDetail(custom)

  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const editor = await screen.findByRole('dialog', { name: 'tools.createTool.editTitle' })
  expect(await within(editor).findByRole('alert')).toBeInTheDocument()
  expect(
    within(editor).queryByRole('button', { name: 'common.operation.save' }),
  ).not.toBeInTheDocument()

  await user.click(within(editor).getByRole('button', { name: 'common.operation.retry' }))
  expect(
    await within(editor).findByRole('textbox', { name: /^tools.createTool.name\b/ }),
  ).toHaveValue('Search API')
  expect(within(editor).getByRole('button', { name: 'common.operation.save' })).toBeInTheDocument()
})

it('does not reopen the custom tool form on the values it had before a save', async () => {
  const user = userEvent.setup()
  renderDetail(custom)
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  const editor = await screen.findByRole('dialog', { name: 'tools.createTool.editTitle' })
  await user.click(await within(editor).findByRole('button', { name: 'common.operation.save' }))
  await waitFor(() => expect(editor).not.toBeInTheDocument())

  api.customDetail.mockRejectedValue(unavailable())
  await user.click(screen.getByRole('button', { name: 'tools.createTool.editAction' }))
  const reopened = await screen.findByRole('dialog', { name: 'tools.createTool.editTitle' })
  expect(await within(reopened).findByRole('alert')).toBeInTheDocument()
  expect(
    within(reopened).queryByRole('button', { name: 'common.operation.save' }),
  ).not.toBeInTheDocument()
})

it('offers to retry a workflow tool that fails to load, without an editor', async () => {
  const user = userEvent.setup()
  api.workflowDetail.mockRejectedValueOnce(unavailable())
  renderDetail(workflow)
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(screen.queryByText('TOOLS.CREATETOOL.TOOLINPUT.TITLE')).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'tools.createTool.editAction' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(await screen.findByText('query')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'tools.createTool.editAction' })).toBeEnabled()
})

const openWorkflowEditor = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(await screen.findByRole('button', { name: 'tools.createTool.editAction' }))
  return screen.findByRole('dialog', { name: 'navigation.common.workflowAsTool' })
}
const nameField = /^tools.createTool.name\b/

it('opens the workflow tool form on the current tool instead of the cached one', async () => {
  const user = userEvent.setup()
  renderDetail(workflow)
  expect(await screen.findByText('query')).toBeInTheDocument()

  // Someone else renames the tool after this page read it.
  const reload = createDeferred<Awaited<ReturnType<typeof api.workflowDetail>>>()
  api.workflowDetail.mockReturnValueOnce(reload.promise)
  const editor = await openWorkflowEditor(user)
  await waitFor(() => expect(api.workflowDetail).toHaveBeenCalledTimes(2))
  expect(within(editor).queryByRole('textbox', { name: nameField })).not.toBeInTheDocument()

  await act(async () => reload.resolve({ ...workflowDetail, label: 'Renamed elsewhere' }))
  expect(await within(editor).findByRole('textbox', { name: nameField })).toHaveValue(
    'Renamed elsewhere',
  )
})

it('does not open the workflow tool form on a read that was already under way', async () => {
  const user = userEvent.setup()
  const { queryClient } = renderDetail(workflow)
  expect(await screen.findByText('query')).toBeInTheDocument()
  const earlier = createDeferred<Awaited<ReturnType<typeof api.workflowDetail>>>()
  api.workflowDetail
    .mockReturnValueOnce(earlier.promise)
    .mockResolvedValueOnce({ ...workflowDetail, label: 'Renamed elsewhere' })
  act(
    () =>
      void queryClient.refetchQueries({
        queryKey: consoleQuery.workspaces.current.toolProvider.workflow.get.get.key(),
      }),
  )
  await waitFor(() => expect(api.workflowDetail).toHaveBeenCalledTimes(2))

  const editor = await openWorkflowEditor(user)
  await act(async () => earlier.resolve(workflowDetail))
  expect(await within(editor).findByRole('textbox', { name: nameField })).toHaveValue(
    'Renamed elsewhere',
  )
})

it('keeps the workflow tool editor blocked when reloading after a save fails', async () => {
  const user = userEvent.setup()
  renderDetail(workflow)
  const editor = await openWorkflowEditor(user)
  await user.click(await within(editor).findByRole('button', { name: 'common.operation.save' }))
  const confirm = await screen.findByRole('dialog', { name: 'tools.createTool.confirmTitle' })
  api.workflowDetail.mockRejectedValue(unavailable())
  await user.click(within(confirm).getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() => expect(editor).not.toBeInTheDocument())

  const reopened = await openWorkflowEditor(user)
  expect(await within(reopened).findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(
    within(reopened).queryByRole('button', { name: 'common.operation.save' }),
  ).not.toBeInTheDocument()

  api.workflowDetail.mockResolvedValue({ ...workflowDetail, label: 'Saved name' })
  await user.click(within(reopened).getByRole('button', { name: 'common.operation.retry' }))
  expect(await within(reopened).findByRole('textbox', { name: nameField })).toHaveValue(
    'Saved name',
  )
})

it('keeps the workflow tool draft while the tool reloads in the background or fails to', async () => {
  const user = userEvent.setup()
  const { queryClient } = renderDetail(workflow)
  const editor = await openWorkflowEditor(user)
  const name = await within(editor).findByRole('textbox', { name: nameField })
  await user.clear(name)
  await user.type(name, 'Draft')
  const detailKey = consoleQuery.workspaces.current.toolProvider.workflow.get.get.queryKey({
    input: { query: { workflow_tool_id: 'workflow-id' } },
  })

  const reloadDetail = () =>
    act(async () => {
      await queryClient.invalidateQueries({ queryKey: detailKey })
      // TanStack Query notifies the components in a later task.
      await new Promise((resolve) => setTimeout(resolve))
    })

  api.workflowDetail.mockResolvedValueOnce({ ...workflowDetail, label: 'Renamed elsewhere' })
  await reloadDetail()
  expect(name).toBeInTheDocument()
  expect(name).toHaveValue('Draft')

  api.workflowDetail.mockRejectedValueOnce(unavailable())
  await reloadDetail()
  expect(queryClient.getQueryState(detailKey)?.status).toBe('error')
  expect(name).toBeInTheDocument()
  expect(name).toHaveValue('Draft')
})
