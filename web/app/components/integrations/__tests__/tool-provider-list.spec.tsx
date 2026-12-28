import type { ComponentProps } from 'react'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { createRouterTestRenderer } from '@/test/navigation'
import { renderWithNuqs as renderWithNuqsWithoutRouter } from '@/test/nuqs-testing'
import { ToolProviderList } from '../tool-provider-list'

const renderWithNuqs = createRouterTestRenderer(renderWithNuqsWithoutRouter)

const api = vi.hoisted(() => ({
  custom:
    vi.fn<typeof import('@/service/console').consoleClient.workspaces.current.tools.api.get>(),
  workflow:
    vi.fn<typeof import('@/service/console').consoleClient.workspaces.current.tools.workflow.get>(),
  customTools:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.tools.get
    >(),
  createCustom:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.add.post
    >(),
  parseSchema:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.schema.post
    >(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.tools.api.get': api.custom,
      'workspaces.current.tools.workflow.get': api.workflow,
      'workspaces.current.toolProvider.api.tools.get': api.customTools,
      'workspaces.current.toolProvider.api.add.post': api.createCustom,
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.toolProvider.api.schema.post': api.parseSchema,
    }),
  }
})

const custom = createToolProviderFixture({
  id: 'custom',
  name: 'my-api',
  type: 'api',
  label: { en_US: 'My API Tool' },
  author: 'Custom Author',
  labels: ['api'],
})
const workflow = createToolProviderFixture({
  id: 'workflow',
  name: 'workflow-tool',
  type: 'workflow',
  label: { en_US: 'Workflow Tool' },
  author: 'Workflow Author',
  labels: ['productivity'],
})
type Provider = typeof custom
type RenderOptions = {
  category: ComponentProps<typeof ToolProviderList>['category']
  permissions?: string[]
  customTools?: Provider[]
  workflowTools?: Provider[]
  seeded?: boolean
}
const renderProviderList = ({
  category,
  permissions = ['tool.manage'],
  customTools = [custom],
  workflowTools = [workflow],
  seeded = true,
}: RenderOptions) => {
  // The app's client refreshes the catalog a write declares.
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  if (seeded) {
    queryClient.setQueryData(consoleQuery.workspaces.current.tools.api.get.queryKey(), customTools)
    queryClient.setQueryData(
      consoleQuery.workspaces.current.tools.workflow.get.queryKey(),
      workflowTools,
    )
  }
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    queryClient,
    workspacePermissionKeys: permissions,
  })
  return renderWithNuqs(
    <Wrapper>
      <ToolProviderList
        category={category}
        layout={({ body, toolbar }) => (
          <>
            {toolbar}
            {body}
          </>
        )}
      />
    </Wrapper>,
  )
}

beforeEach(() => {
  api.custom.mockReset().mockResolvedValue([custom])
  api.workflow.mockReset().mockResolvedValue([workflow])
  api.customTools.mockReset().mockResolvedValue([])
  api.createCustom.mockReset().mockResolvedValue({ result: 'success' })
  api.parseSchema.mockReset().mockResolvedValue({
    parameters_schema: [],
    credentials_schema: [],
    warning: {},
    schema_type: 'openapi',
  })
})
afterEach(async () => {
  await act(async () => cleanup())
})

it.each([
  { category: 'api', name: /My API Tool/, author: 'Custom Author', label: 'api' },
  { category: 'workflow', name: /Workflow Tool/, author: 'Workflow Author', label: 'productivity' },
] as const)(
  'lets read-only users browse the $category catalog',
  async ({ category, name, author, label }) => {
    renderProviderList({ category, permissions: [], seeded: false })
    const card = await screen.findByRole('button', { name })
    expect(card).toHaveTextContent(author)
    expect(card).toHaveTextContent(label)
    expect(
      screen.queryByRole('button', { name: 'tools.addSwaggerAPIAsTool' }),
    ).not.toBeInTheDocument()
  },
)

it('matches localized labels and restores the list when search is cleared', async () => {
  const user = userEvent.setup()
  const search = createToolProviderFixture({
    id: 'search',
    name: 'search-api',
    type: 'api',
    label: { en_US: 'Search API', zh_Hans: '谷歌搜索' },
  })
  renderProviderList({ category: 'api', customTools: [custom, search] })
  await user.type(screen.getByRole('searchbox'), '谷歌')
  expect(screen.getByRole('button', { name: /Search API/ })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /My API Tool/ })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
  expect(screen.getByRole('button', { name: /My API Tool/ })).toBeInTheDocument()
})

it('opens and closes the details of a provider', async () => {
  const user = userEvent.setup()
  renderProviderList({ category: 'api' })
  const card = screen.getByRole('button', { name: /My API Tool/ })
  await user.click(card)
  const detail = await screen.findByRole('dialog', { name: 'My API Tool' })
  expect(card).toHaveAttribute('aria-current', 'true')
  await user.click(within(detail).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(card).not.toHaveAttribute('aria-current')
})

it.each([
  { category: 'api', request: api.custom, name: /My API Tool/ },
  { category: 'workflow', request: api.workflow, name: /Workflow Tool/ },
] as const)(
  'offers to retry a failed $category catalog instead of the empty state',
  async ({ category, request, name }) => {
    const user = userEvent.setup()
    request.mockRejectedValueOnce(new Error('Unavailable'))
    renderProviderList({ category, seeded: false })
    expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
    expect(
      screen.queryByRole('button', { name: 'tools.createSwaggerAPIAsTool' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: /tools.workflowToolEmpty.goToStudio/ }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(await screen.findByRole('button', { name })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'navigation.menus.tools' })).toHaveFocus()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  },
)

it('distinguishes an empty workflow catalog from a search with no matches', async () => {
  const user = userEvent.setup()
  const { unmount } = renderProviderList({ category: 'workflow', workflowTools: [] })
  expect(screen.getByRole('link', { name: /tools.workflowToolEmpty.goToStudio/ })).toHaveAttribute(
    'href',
    '/apps',
  )
  unmount()
  renderProviderList({ category: 'workflow' })
  await user.type(screen.getByRole('searchbox'), 'not-found')
  expect(screen.queryByRole('button', { name: /Workflow Tool/ })).not.toBeInTheDocument()
  expect(
    screen.queryByRole('link', { name: /tools.workflowToolEmpty.goToStudio/ }),
  ).not.toBeInTheDocument()
})

it.each([
  { initial: [], entry: 'tools.createSwaggerAPIAsTool' },
  { initial: [custom], entry: 'tools.addSwaggerAPIAsTool' },
])('creates a custom tool through $entry and refreshes the catalog', async ({ initial, entry }) => {
  const user = userEvent.setup()
  const created = createToolProviderFixture({
    id: 'created',
    name: 'New Collection',
    type: 'api',
    label: { en_US: 'New Collection' },
  })
  api.custom.mockResolvedValue([...initial, created])
  renderProviderList({ category: 'api', customTools: initial })
  await user.click(screen.getByRole('button', { name: entry }))
  const drawer = await screen.findByRole('dialog', { name: 'tools.createTool.title' })
  await user.type(
    within(drawer).getByRole('textbox', { name: /tools.createTool.name/ }),
    'New Collection',
  )
  const schema = JSON.stringify({
    openapi: '3.0.0',
    info: { title: 'Weather', version: '1.0.0' },
    servers: [{ url: 'https://weather.example.com' }],
    paths: {},
  })
  await user.click(within(drawer).getByPlaceholderText('tools.createTool.schemaPlaceHolder'))
  await user.paste(schema)
  await waitFor(() => expect(api.parseSchema).toHaveBeenCalledWith({ body: { schema } }))
  await user.click(within(drawer).getByRole('button', { name: 'common.operation.save' }))
  await waitFor(() =>
    expect(api.createCustom).toHaveBeenCalledWith({
      body: expect.objectContaining({
        provider: 'New Collection',
        schema,
        schema_type: 'openapi',
        credentials: { auth_type: 'none' },
      }),
    }),
  )
  expect(await screen.findByRole('button', { name: /New Collection/ })).toBeInTheDocument()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'tools.createSwaggerAPIAsTool' }),
  ).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'tools.addSwaggerAPIAsTool' })).toBeInTheDocument()
})

it('discards an unfinished custom tool and links to the API tool documentation', async () => {
  const user = userEvent.setup()
  renderProviderList({ category: 'api', customTools: [] })
  expect(screen.getByRole('link', { name: 'tools.swaggerAPIAsToolTip' })).toHaveAttribute(
    'href',
    expect.stringContaining('/workspace/tools#swagger-api'),
  )
  await user.click(screen.getByRole('button', { name: 'tools.createSwaggerAPIAsTool' }))
  let form = await screen.findByRole('dialog', { name: 'tools.createTool.title' })
  await user.type(
    within(form).getByRole('textbox', { name: /tools.createTool.name/ }),
    'Unfinished',
  )
  await user.click(within(form).getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: 'tools.createSwaggerAPIAsTool' }))
  form = await screen.findByRole('dialog', { name: 'tools.createTool.title' })
  expect(within(form).getByRole('textbox', { name: /tools.createTool.name/ })).toHaveValue('')
  expect(api.createCustom).not.toHaveBeenCalled()
})
