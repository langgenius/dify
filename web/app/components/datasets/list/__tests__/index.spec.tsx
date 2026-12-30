import type { StepByStepTourSessionState } from '@/app/components/step-by-step-tour/types'
import type { consoleClient } from '@/service/console'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { zKnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { stepByStepTourSessionAtom } from '@/app/components/step-by-step-tour/state'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { mockIntersectionObserver } from '@/test/intersection-observer'
import { createKnowledgeSpaceFixture } from '@/test/knowledge-space'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import List from '../index'

const testNavigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  testNavigation,
)

const api = vi.hoisted(() => ({
  datasets: vi.fn<typeof consoleClient.datasets.get>(),
  knowledgeFsFeatures: vi.fn<typeof consoleClient.knowledgeFs.features.get>(),
  knowledgeSpaces: vi.fn<typeof consoleClient.knowledgeFs.spaces.get>(),
  members: vi.fn<typeof consoleClient.workspaces.current.members.get>(),
}))
// boundary: Serve the two lists and their permissions without a live console backend.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.get': api.datasets,
      'datasets.apiBaseInfo.get': async () => ({ api_base_url: 'https://api.example.test' }),
      'datasets.externalKnowledgeApi.get': async () => ({ data: [] }),
      'tags.get': async () => [{ id: 'tag-1', name: 'Research', type: 'knowledge' }],
      'datasets.knowledgeFsUpgradeJobs.get': async () => ({ data: [] }),
      'knowledgeFs.features.get': api.knowledgeFsFeatures,
      'knowledgeFs.spaces.get': api.knowledgeSpaces,
      'workspaces.current.members.get': api.members,
    }),
  }
})

const datasetPage = (data = [createDatasetFixture()], page = 1, hasMore = false) => ({
  data,
  page,
  total: data.length,
  limit: 30,
  has_more: hasMore,
})

let intersect: ReturnType<typeof mockIntersectionObserver>

function setup(
  options: ConsoleQueryTestOptions = {},
  tour?: StepByStepTourSessionState,
  searchParams = '',
) {
  const queryClient = options.queryClient ?? createConsoleQueryClient()
  const store = createStore()
  store.set(queryClientAtom, queryClient)
  if (tour) store.set(stepByStepTourSessionAtom, tour)
  const { wrapper: Nuqs, onUrlUpdate } = createNuqsTestWrapper({ searchParams, hasMemory: true })
  const rendered = renderWithConsoleQuery(
    <Nuqs>
      <JotaiProvider store={store}>
        <List />
      </JotaiProvider>
    </Nuqs>,
    {
      queryClient,
      currentWorkspace: { role: 'owner' },
      workspacePermissionKeys: [
        'dataset.create_and_management',
        'dataset.external.connect',
        'dataset.tag.manage',
      ],
      systemFeatures: { rbac_enabled: true },
      features: {},
      ...options,
    },
  )
  return { ...rendered, onUrlUpdate, user: userEvent.setup() }
}

beforeEach(() => {
  api.datasets.mockReset().mockResolvedValue(datasetPage())
  api.members.mockReset().mockResolvedValue({
    accounts: [
      {
        avatar_url: null,
        email: 'ada@example.com',
        id: 'creator-1',
        name: 'Ada',
        role: 'normal',
        status: 'active',
      },
    ],
  })
  api.knowledgeFsFeatures.mockReset()
  api.knowledgeSpaces.mockReset().mockResolvedValue({
    data: [
      zKnowledgeFsSpaceListItemResponse.parse({ ...createKnowledgeSpaceFixture(), linked_apps: 0 }),
    ],
    has_more: false,
    limit: 30,
    page: 1,
  })
  testNavigation.router.push.mockReset()
  intersect = mockIntersectionObserver()
})
afterEach(() => vi.unstubAllGlobals())

it('renders real knowledge cards linking to their documents', async () => {
  setup()
  expect(await screen.findByRole('link', { name: 'Test Dataset' })).toHaveAttribute(
    'href',
    `/datasets/${TEST_DATASET_ID}/documents`,
  )
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument()
})

it('offers creation from the first empty state only when permitted', async () => {
  api.datasets.mockResolvedValue(datasetPage([]))
  setup({ workspacePermissionKeys: ['dataset.create_and_management'] })
  expect(await screen.findByText('dataset.firstEmpty.title')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: /dataset.firstEmpty.pipelineTitle/ })).toHaveAttribute(
    'href',
    '/datasets/create-from-pipeline',
  )
  expect(
    screen.queryByRole('button', { name: 'dataset.externalAPIPanelTitle' }),
  ).not.toBeInTheDocument()
})

it('shows a permission empty state without dataset creation access', async () => {
  api.datasets.mockResolvedValue(datasetPage([]))
  setup({ workspacePermissionKeys: [] })
  expect(await screen.findByText('dataset.firstEmpty.noCreatePermission')).toBeInTheDocument()
  expect(screen.queryByText('dataset.firstEmpty.title')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.create' })).not.toBeInTheDocument()
})

it('uses the filtered empty state when an owner requests all knowledge', async () => {
  api.datasets.mockImplementation(async ({ query }: Parameters<typeof api.datasets>[0] = {}) =>
    datasetPage(query?.include_all ? [] : [createDatasetFixture()]),
  )
  const { user } = setup()
  await screen.findByRole('link', { name: 'Test Dataset' })
  await user.click(screen.getByRole('checkbox', { name: 'dataset.allKnowledge' }))
  await waitFor(() =>
    expect(screen.getByRole('status')).toHaveTextContent('dataset.filterEmpty.noKnowledge'),
  )
  expect(api.datasets).toHaveBeenLastCalledWith({
    query: expect.objectContaining({ include_all: true }),
  })
  expect(screen.queryByText('dataset.firstEmpty.title')).not.toBeInTheDocument()
})

it('does not expose the all-knowledge toggle to a non-owner', () => {
  setup({ currentWorkspace: { role: 'admin' } })
  expect(screen.queryByRole('checkbox', { name: 'dataset.allKnowledge' })).not.toBeInTheDocument()
})

it('keeps previous cards and delays the empty announcement until search settles', async () => {
  const pending = createDeferred<ReturnType<typeof datasetPage>>()
  api.datasets.mockResolvedValueOnce(datasetPage()).mockReturnValue(pending.promise)
  const { user } = setup()
  await screen.findByRole('link', { name: 'Test Dataset' })
  const search = screen.getByRole('searchbox')
  await user.type(search, 'missing')
  expect(screen.getByRole('status')).toBeEmptyDOMElement()
  await waitFor(() =>
    expect(api.datasets).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ keyword: 'missing' }),
    }),
  )
  expect(screen.getByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
  expect(screen.getByRole('status')).toBeEmptyDOMElement()
  await act(async () => pending.resolve(datasetPage([])))
  await waitFor(() =>
    expect(screen.getByRole('status')).toHaveTextContent('dataset.filterEmpty.noKnowledge'),
  )
  expect(search).toHaveFocus()
  await user.type(search, ' again')
  expect(screen.getByRole('status')).toBeEmptyDOMElement()
})

it('filters by real tag IDs and restores the list after clearing tags', async () => {
  api.datasets.mockImplementation(async ({ query }: Parameters<typeof api.datasets>[0] = {}) =>
    datasetPage(query?.tag_ids?.length ? [] : [createDatasetFixture()]),
  )
  const { user } = setup()
  await screen.findByRole('link', { name: 'Test Dataset' })
  await user.click(screen.getByRole('combobox', { name: 'common.tag.placeholder' }))
  await user.click(await screen.findByRole('option', { name: 'Research' }))
  await user.keyboard('{Escape}')
  await waitFor(() =>
    expect(api.datasets).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ tag_ids: ['tag-1'] }),
    }),
  )
  await waitFor(() =>
    expect(screen.getByRole('status')).toHaveTextContent('dataset.filterEmpty.noKnowledge'),
  )
  await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
  expect(await screen.findByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
})

it('opens real tag management from the filter and closes it', async () => {
  const { user } = setup()
  await user.click(screen.getByRole('combobox', { name: 'common.tag.placeholder' }))
  await user.click(screen.getByRole('button', { name: 'common.tag.manageTags' }))
  const dialog = await screen.findByRole('dialog', { name: 'common.tag.manageTags' })
  expect(within(dialog).getByRole('textbox', { name: 'common.tag.addNew' })).toBeInTheDocument()
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})

it('opens and closes the external API panel through its actual controls', async () => {
  const { user } = setup()
  await user.click(screen.getByRole('button', { name: 'dataset.externalAPIPanelTitle' }))
  expect(
    await screen.findByRole('button', { name: 'dataset.createExternalAPI' }),
  ).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  expect(
    screen.queryByRole('button', { name: 'dataset.createExternalAPI' }),
  ).not.toBeInTheDocument()
})

it('shows loading until the first page arrives without flashing the first empty state', async () => {
  const pending = createDeferred<ReturnType<typeof datasetPage>>()
  api.datasets.mockReturnValue(pending.promise)
  setup()
  expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  expect(screen.queryByText('dataset.firstEmpty.title')).not.toBeInTheDocument()
  await act(async () => pending.resolve(datasetPage([])))
  expect(await screen.findByText('dataset.firstEmpty.title')).toBeInTheDocument()
  expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
})

it('appends the next page once, retaining existing cards while it loads', async () => {
  const pending = createDeferred<ReturnType<typeof datasetPage>>()
  api.datasets
    .mockResolvedValueOnce(datasetPage(undefined, 1, true))
    .mockReturnValue(pending.promise)
  setup()
  await screen.findByRole('link', { name: 'Test Dataset' })
  intersect(false)
  expect(api.datasets).toHaveBeenCalledTimes(1)
  intersect()
  await waitFor(() =>
    expect(api.datasets).toHaveBeenCalledWith({ query: expect.objectContaining({ page: 2 }) }),
  )
  expect(screen.getByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
  intersect()
  expect(api.datasets).toHaveBeenCalledTimes(2)
  await act(async () =>
    pending.resolve(
      datasetPage([createDatasetFixture({ id: 'dataset-2', name: 'Next Dataset' })], 2),
    ),
  )
  expect(await screen.findByRole('link', { name: 'Next Dataset' })).toHaveAttribute(
    'href',
    '/datasets/dataset-2/documents',
  )
  expect(screen.getByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
  intersect()
  expect(api.datasets).toHaveBeenCalledTimes(2)
})

it('does not paginate stale results while changed filters are pending', async () => {
  const pending = createDeferred<ReturnType<typeof datasetPage>>()
  api.datasets
    .mockResolvedValueOnce(datasetPage(undefined, 1, true))
    .mockReturnValue(pending.promise)
  const { user } = setup()
  await screen.findByRole('link', { name: 'Test Dataset' })
  await user.type(screen.getByRole('searchbox'), 'filtered')
  await waitFor(() =>
    expect(api.datasets).toHaveBeenCalledWith({
      query: expect.objectContaining({ page: 1, keyword: 'filtered' }),
    }),
  )
  intersect()
  expect(api.datasets).toHaveBeenCalledTimes(2)
  expect(api.datasets).not.toHaveBeenCalledWith({ query: expect.objectContaining({ page: 2 }) })
  await act(async () => pending.resolve(datasetPage([])))
  await waitFor(() =>
    expect(screen.getByRole('status')).toHaveTextContent('dataset.filterEmpty.noKnowledge'),
  )
})

it.each([
  ['dataset.firstEmpty.createTitle', '/datasets/create'],
  ['dataset.firstEmpty.pipelineTitle', '/datasets/create-from-pipeline'],
  ['dataset.connectDataset', '/datasets/connect'],
])('opens the %s creation route from the header', async (label, path) => {
  const { user } = setup()
  await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
  await user.click(screen.getByRole('menuitem', { name: label }))
  expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(path)
})

it('offers only external connection when the workspace cannot create internal datasets', async () => {
  api.datasets.mockResolvedValue(datasetPage([]))
  const { user } = setup({ workspacePermissionKeys: ['dataset.external.connect'] })
  expect(await screen.findByRole('link', { name: /dataset.connectDataset/ })).toHaveAttribute(
    'href',
    '/datasets/connect',
  )
  expect(
    screen.queryByRole('link', { name: /dataset.firstEmpty.createTitle/ }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
  expect(screen.getAllByRole('menuitem')).toHaveLength(1)
  await user.click(screen.getByRole('menuitem', { name: 'dataset.connectDataset' }))
  expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith('/datasets/connect')
})

it('opens the creation walkthrough menu', async () => {
  setup({}, { activeTaskId: 'knowledge', activeGuideIndex: 0 })
  const menu = await screen.findByRole('menu', { hidden: true })
  expect(
    within(menu).getByRole('menuitem', { name: 'dataset.firstEmpty.createTitle', hidden: true }),
  ).toBeInTheDocument()
})

it('opens only the first real card menu for the knowledge management walkthrough', async () => {
  api.datasets.mockResolvedValue(
    datasetPage([
      createDatasetFixture({ id: 'first', name: 'First', permission_keys: ['dataset.acl.edit'] }),
      createDatasetFixture({ id: 'second', name: 'Second', permission_keys: ['dataset.acl.edit'] }),
    ]),
  )
  setup(
    {},
    { activeTaskId: 'knowledge', activeGuideIndex: 1, activeGuideGroup: 'knowledgeWithDatasets' },
  )
  await screen.findByRole('link', { name: 'First' })
  await waitFor(() =>
    expect(
      screen
        .getAllByRole('button', { name: /common\.operation\.moreActionsFor/ })
        .map((button) => button.getAttribute('aria-expanded')),
    ).toEqual(['true', 'false']),
  )
  expect(screen.getAllByRole('menu', { hidden: true })).toHaveLength(1)
})

it('restores creators from the URL and persists new creator selections', async () => {
  const { onUrlUpdate, user } = setup({}, undefined, '?creator_ids=creator-2')
  await waitFor(() =>
    expect(api.datasets).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ creator_ids: ['creator-2'] }),
    }),
  )

  await user.click(screen.getByRole('combobox', { name: 'dataset.creatorFilter.creators: 1' }))
  await user.click(await screen.findByRole('option', { name: 'Ada' }))

  await waitFor(() =>
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('creator_ids')).toBe(
      'creator-2;creator-1',
    ),
  )
  await waitFor(() =>
    expect(api.datasets).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ creator_ids: ['creator-2', 'creator-1'] }),
    }),
  )
})

describe('KnowledgeFS view', () => {
  const classicView = { name: 'knowledgeSpace.view.classic' }
  const agentView = { name: 'knowledgeSpace.view.agent knowledgeSpace.view.beta' }
  const guideButton = { name: 'knowledgeSpace.guide.open' }

  it('keeps the classic list without requesting KnowledgeFS when it is disabled', async () => {
    setup(
      { features: { enable_knowledge_fs: false }, knowledgeFsFeatures: null },
      undefined,
      '?view=agent',
    )

    expect(await screen.findByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', guideButton)).not.toBeInTheDocument()
    expect(api.knowledgeFsFeatures).not.toHaveBeenCalled()
    expect(api.knowledgeSpaces).not.toHaveBeenCalled()
  })

  it('explains the two choices within an empty classic list without loading Agent data', async () => {
    api.datasets.mockResolvedValue(datasetPage([]))
    setup({ features: { enable_knowledge_fs: true } })
    expect(await screen.findByText('knowledgeSpace.classicEmptyChoice')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(api.knowledgeSpaces).not.toHaveBeenCalled()
  })

  it('renders the tabs before KnowledgeFS capabilities resolve', () => {
    api.knowledgeFsFeatures.mockReturnValue(new Promise(() => {}))
    setup({ features: { enable_knowledge_fs: true }, knowledgeFsFeatures: null })

    expect(screen.getByRole('tab', { ...classicView, selected: true })).toBeInTheDocument()
    expect(screen.getByRole('tab', { ...agentView, selected: false })).toBeInTheDocument()
  })

  it('restores separate search and creator filters when returning to each tab', async () => {
    const { onUrlUpdate, user } = setup(
      { features: { enable_knowledge_fs: true } },
      undefined,
      '?creator_ids=creator-1',
    )
    await screen.findByRole('link', { name: 'Test Dataset' })
    await user.type(screen.getByRole('searchbox'), 'classic')
    await user.click(screen.getByRole('tab', agentView))
    expect(await screen.findByRole('region', { name: 'knowledgeSpace.new' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Test Dataset' })).not.toBeInTheDocument()
    expect(screen.getByRole('searchbox')).toHaveValue('')
    await waitFor(() =>
      expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('view')).toBe('agent'),
    )
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('creator_ids')).toBe(false)

    await user.type(screen.getByRole('searchbox'), 'handbook')
    await waitFor(() =>
      expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('query')).toBe('handbook'),
    )
    await user.click(screen.getByRole('tab', classicView))
    expect(await screen.findByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
    expect(screen.getByRole('searchbox')).toHaveValue('classic')
    await waitFor(() =>
      expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('view')).toBe(false),
    )
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('creator_ids')).toBe('creator-1')

    await user.click(screen.getByRole('tab', agentView))
    await screen.findByRole('region', { name: 'knowledgeSpace.new' })
    expect(screen.getByRole('searchbox')).toHaveValue('handbook')
  })

  it('keeps focus on the selected tab when switching with the keyboard', async () => {
    const { user } = setup({ features: { enable_knowledge_fs: true } })
    const classic = screen.getByRole('tab', classicView)

    act(() => classic.focus())
    await user.keyboard('{ArrowRight}')
    expect(await screen.findByRole('region', { name: 'knowledgeSpace.new' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { ...agentView, selected: true })).toHaveFocus()

    await user.keyboard('{ArrowLeft}')
    expect(await screen.findByRole('link', { name: 'Test Dataset' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { ...classicView, selected: true })).toHaveFocus()
  })

  // spec: knowledge-spaces/open-the-agent-view-from-a-shared-link
  it('restores the Agent view from the URL', async () => {
    setup({ features: { enable_knowledge_fs: true } }, undefined, '?view=agent')

    expect(await screen.findByRole('region', { name: 'knowledgeSpace.new' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { ...agentView, selected: true })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Support knowledge' })).toBeInTheDocument()
    expect(api.datasets).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  // spec: knowledge-spaces/switch-lists-without-an-interruption
  // spec: knowledge-spaces/reopen-the-guide-from-the-agent-list
  it('offers the guide only inside the Agent list and opens it on request', async () => {
    const { user } = setup({ features: { enable_knowledge_fs: true } })

    await screen.findByRole('link', { name: 'Test Dataset' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', guideButton)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeSpace.createClassic' })).toBeInTheDocument()

    await user.click(screen.getByRole('tab', agentView))
    await screen.findByRole('link', { name: 'Support knowledge' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    const agent = within(screen.getByRole('region', { name: 'knowledgeSpace.new' }))
    expect(agent.getByRole('link', { name: 'knowledgeCreate.createTitle' })).toBeInTheDocument()
    const trigger = agent.getByRole('button', guideButton)
    expect(screen.getByRole('button', guideButton)).toBe(trigger)
    await user.click(trigger)
    expect(
      await screen.findByRole('dialog', { name: 'knowledgeSpace.guide.organize.title' }),
    ).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByRole('tab', { ...agentView, selected: true })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Support knowledge' })).toBeInTheDocument()
  })
})
