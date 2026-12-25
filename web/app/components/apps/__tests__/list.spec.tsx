import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { ReactNode } from 'react'
import type { StepByStepTourSessionState } from '@/app/components/step-by-step-tour/types'
import type { consoleClient } from '@/service/console'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { zAppPagination } from '@dify/contracts/api/console/apps/zod.gen'
import { focusManager } from '@tanstack/react-query'
import {
  act,
  fireEvent,
  render as renderWithoutRouter,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { AppDetailTop } from '@/app/components/app-sidebar/app-detail-top'
import { stepByStepTourSessionAtom } from '@/app/components/step-by-step-tour/state'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import { prefetchQuery } from '@/service/prefetch-query'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import {
  createConsoleQueryClient,
  renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter,
} from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { mockIntersectionObserver } from '@/test/intersection-observer'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { AppACLPermission } from '@/utils/permission'
import { List } from '../list'
import { getStudioRouteQueries } from '../queries'

const testNavigation = createTestNavigation({ url: '/apps' })
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  testNavigation,
)

const api = vi.hoisted(() => ({
  apps: vi.fn<typeof consoleClient.apps.get>(),
  delete: vi.fn<typeof consoleClient.apps.byAppId.delete>(),
  star: vi.fn<typeof consoleClient.apps.byAppId.star.post>(),
  unstar: vi.fn<typeof consoleClient.apps.byAppId.star.delete>(),
  starred: vi.fn<typeof consoleClient.apps.starred.get>(),
  online: vi.fn<typeof consoleClient.apps.workflows.onlineUsers.post>(),
  learn: vi.fn<typeof consoleClient.explore.apps.learnDify.get>(),
  searchParams: new URLSearchParams(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const { unavailableAppRetentionAdjustment } = await import('@/test/fixtures/app')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'billing.appRetentionAdjustment.get': async () => unavailableAppRetentionAdjustment,
      'features.get': async () => createFeaturesFixture(),
      'apps.get': api.apps,
      'apps.byAppId.delete': api.delete,
      'apps.byAppId.star.post': api.star,
      'apps.byAppId.star.delete': api.unstar,
      'apps.starred.get': api.starred,
      'apps.workflows.onlineUsers.post': api.online,
      'explore.apps.learnDify.get': api.learn,
      'explore.apps.get': async () => ({ recommended_apps: [], categories: [] }),
      'tags.get': async () => [{ id: 'tag-1', name: 'Research', type: 'app' }],
    }),
  }
})

const app = (overrides: Partial<AppPartial> = {}) => ({
  ...createAppDetailFixture({ id: 'app-1', name: 'Chat app', maintainer: 'creator-1' }),
  status: 'normal' as const,
  permission_keys: [AppACLPermission.Edit],
  ...overrides,
})
const apps = [app(), app({ id: 'app-2', name: 'Workflow app', mode: 'workflow' })]
const page = (data = apps, pageNumber = 1, hasMore = false) =>
  zAppPagination.parse({
    data,
    page: pageNumber,
    limit: 30,
    has_more: hasMore,
    total: data.length,
  })
const search = () =>
  screen.getByRole('searchbox', { name: 'app.gotoAnything.actions.searchApplications' })
const catalog = () => screen.getByRole('region', { name: 'navigation.menus.apps' })
const emptyStatus = () => screen.getByRole('status', { name: '' })
const openTagFilter = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole('combobox', { name: 'common.tag.placeholder' }))
  await user.click(await screen.findByRole('option', { name: 'Research' }))
  await user.keyboard('{Escape}')
}

const learnApp = {
  app_id: 'learn-dify-template',
  app: {
    id: 'learn-dify-template-source',
    mode: 'chat',
    icon_type: 'emoji',
    icon: '🤖',
    icon_background: '#fff',
    icon_url: '',
    name: 'Learn Dify Template',
  },
  description: 'Learn how to build with Dify',
  copyright: '',
  privacy_policy: null,
  custom_disclaimer: null,
  categories: ['Assistant'],
  position: 1,
  is_listed: true,
  can_trial: true,
} satisfies RecommendedAppResponse

let intersect: ReturnType<typeof mockIntersectionObserver>

async function setup(
  searchParams = '',
  {
    waitForResults = true,
    queryClient = createConsoleQueryClient(),
    ...options
  }: ConsoleQueryTestOptions & { waitForResults?: boolean } = {},
  tour?: StepByStepTourSessionState,
) {
  api.searchParams = new URLSearchParams(searchParams)
  queryClient.setQueryData(consoleQuery.workspaces.current.members.get.queryKey({ input: {} }), {
    accounts: [
      {
        id: 'creator-1',
        name: 'Alice',
        avatar_url: null,
        status: 'active',
        member_status: 'active',
        email: 'alice@example.test',
        role: 'admin',
      },
    ],
  })
  const store = createStore()
  store.set(queryClientAtom, queryClient)
  if (tour) store.set(stepByStepTourSessionAtom, tour)
  const onUrlUpdate = vi.fn()
  const onCreateLearnDify = vi.fn()
  const onTryLearnDify = vi.fn()
  const list = <List onCreateLearnDify={onCreateLearnDify} onTryLearnDify={onTryLearnDify} />
  const route = (path: string, params: string, content: ReactNode) => (
    <JotaiProvider store={store}>
      <NuqsTestingAdapter key={path} hasMemory searchParams={params} onUrlUpdate={onUrlUpdate}>
        {content}
      </NuqsTestingAdapter>
    </JotaiProvider>
  )
  let rendered!: ReturnType<typeof renderWithConsoleQuery>
  await act(async () => {
    rendered = renderWithConsoleQuery(route('/apps', searchParams, list), {
      queryClient,
      accountProfile: { id: 'creator-1' },
      features: {},
      workspacePermissionKeys: ['app.create_and_management', 'app.tag.manage'],
      systemFeatures: {
        rbac_enabled: true,
        enable_learn_app: false,
      },
      ...options,
    })
  })
  if (waitForResults)
    await waitFor(() => {
      if (screen.queryByRole('status', { name: 'common.loading' }))
        throw new Error('Still loading apps list')
    })
  const navigate = async (href: string, content: ReactNode) => {
    const [path, params = ''] = href.split('?')
    api.searchParams = new URLSearchParams(params)
    await act(async () => rendered.rerender(route(path!, params, content)))
  }
  return {
    user: userEvent.setup(),
    onUrlUpdate,
    queryClient,
    onCreateLearnDify,
    onTryLearnDify,
    showDetail: () => navigate('/app/app-2/workflow', <AppDetailTop expand onToggle={vi.fn()} />),
    showList: (href: string) => navigate(href, list),
  }
}

beforeEach(() => {
  // Creation dialogs mark their history entry; start each test from a clean one.
  window.history.replaceState(null, '', '/')
  api.apps.mockReset().mockResolvedValue(page())
  api.delete.mockReset().mockResolvedValue(undefined)
  api.star.mockReset().mockResolvedValue({ result: 'success' })
  api.unstar.mockReset().mockResolvedValue({ result: 'success' })
  api.starred.mockReset().mockResolvedValue(page([]))
  api.online.mockReset().mockResolvedValue({ data: [] })
  api.learn.mockReset().mockResolvedValue({ recommended_apps: [learnApp] })
  testNavigation.router.push.mockReset()
  testNavigation.router.replace.mockReset()
  intersect = mockIntersectionObserver()
})
afterEach(() => vi.unstubAllGlobals())

it('renders real starred links before the workspace catalog', async () => {
  api.starred.mockResolvedValue(
    page([app({ id: 'starred', name: 'Starred app', mode: 'workflow', workflow: null })]),
  )
  await setup()
  const lists = within(catalog()).getAllByRole('list')
  expect(lists[0]).toHaveAccessibleName('app.studio.starred')
  expect(lists[1]).toHaveAccessibleName('app.studio.allApps')
  expect(
    within(catalog())
      .getAllByRole('heading', { level: 2 })
      .map((heading) => heading.textContent),
  ).toEqual(['app.studio.starred', 'app.studio.allApps'])
  expect(within(catalog()).getByRole('heading', { name: 'Starred app', level: 3 })).toBeVisible()
  const starredLink = within(lists[0]!).getByRole('link', { name: 'Starred app' })
  expect(starredLink).toHaveAttribute('href', '/app/starred/workflow')
  expect(starredLink).toHaveAccessibleDescription('workflow.common.unpublished')
  expect(within(lists[0]!).getByText('workflow.common.unpublished')).toBeVisible()
  expect(within(lists[1]!).getByRole('link', { name: 'Workflow app' })).toHaveAttribute(
    'href',
    '/app/app-2/workflow',
  )
})

it('shows creation guidance only for an unfiltered empty workspace with creation access', async () => {
  api.apps.mockResolvedValue(page([]))
  const { user } = await setup()
  expect(screen.getByText('app.firstEmpty.title')).toBeInTheDocument()
  expect(screen.queryByText('app.firstEmpty.learnDifyTitle')).not.toBeInTheDocument()
  await user.type(search(), 'missing')
  expect(screen.queryByText('app.firstEmpty.title')).not.toBeInTheDocument()
  await waitFor(() => expect(emptyStatus()).toHaveTextContent('app.filterEmpty.noApps'))
})

it('does not offer creation to a user without workspace creation permission', async () => {
  api.apps.mockResolvedValue(page([]))
  await setup('', { workspacePermissionKeys: [] })
  expect(emptyStatus()).toHaveTextContent('app.filterEmpty.noApps')
  expect(screen.queryByText('app.firstEmpty.title')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.create' })).not.toBeInTheDocument()
})

it.each(['CLOUD', 'COMMUNITY'] as const)(
  'uses the real Learn Dify card for the %s action',
  async (edition) => {
    api.apps.mockResolvedValue(page([]))
    const { user, onCreateLearnDify, onTryLearnDify } = await setup('', {
      systemFeatures: { deployment_edition: edition, enable_learn_app: true },
    })
    await user.click(await screen.findByRole('button', { name: 'Learn Dify Template' }))
    expect(edition === 'CLOUD' ? onTryLearnDify : onCreateLearnDify).toHaveBeenCalledWith(learnApp)
    expect(edition === 'CLOUD' ? onCreateLearnDify : onTryLearnDify).not.toHaveBeenCalled()
  },
)

it('waits for both initial requests before announcing results', async () => {
  const main = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
  const starred = createDeferred<Awaited<ReturnType<typeof api.starred>>>()
  api.apps.mockReturnValue(main.promise)
  api.starred.mockReturnValue(starred.promise)
  await setup('', { waitForResults: false })
  expect(screen.getAllByRole('status', { name: 'common.loading' })).toHaveLength(1)
  expect(screen.queryByText('app.firstEmpty.title')).not.toBeInTheDocument()
  await act(async () => main.resolve(page()))
  expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Chat app' })).not.toBeInTheDocument()
  await act(async () => starred.resolve(page([])))
  expect(await screen.findByRole('link', { name: 'Chat app' })).toBeInTheDocument()
  expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
})

it('queries collaborators only for workflow apps when collaboration is enabled', async () => {
  await setup('', { features: { workflow_collaboration_enabled: true } })
  await waitFor(() => expect(api.online).toHaveBeenCalledWith({ body: { app_ids: ['app-2'] } }))
})

it('pauses favorites polling and focus refreshes during an unstar, then resumes tracking publications', async () => {
  const draft = app({
    name: 'Starred workflow',
    mode: 'workflow',
    workflow: null,
    is_starred: true,
  })
  api.apps.mockResolvedValue(page([draft]))
  api.starred.mockResolvedValue(page([draft]))
  const pending = createDeferred<{ result: 'success' }>()
  api.unstar.mockReturnValueOnce(pending.promise)
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  try {
    const { user, queryClient } = await setup('?published=unpublished', {
      features: { workflow_collaboration_enabled: true },
    })
    expect(screen.getAllByRole('link', { name: draft.name })).toHaveLength(2)

    const favorites = screen.getByRole('list', { name: 'app.studio.starred' })
    await user.click(
      within(favorites).getByRole('button', { name: 'app.studio.starApp: Starred workflow' }),
    )
    await waitFor(() => expect(favorites).not.toBeInTheDocument())
    const reads = api.starred.mock.calls.length
    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: consoleQuery.apps.starred.get.key(),
        refetchType: 'none',
      })
      focusManager.setFocused(false)
      focusManager.setFocused(true)
      await vi.advanceTimersByTimeAsync(10_000)
    })
    expect(api.starred).toHaveBeenCalledTimes(reads)
    expect(screen.getAllByRole('link', { name: draft.name })).toHaveLength(1)

    await act(async () => pending.reject(new Error('Unstar failed')))
    await waitFor(() => expect(screen.getAllByRole('link', { name: draft.name })).toHaveLength(2))
    api.apps.mockResolvedValue(page([]))
    api.starred.mockResolvedValue(page([]))
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    await waitFor(() => expect(screen.queryAllByRole('link', { name: draft.name })).toHaveLength(0))
    expect(emptyStatus()).toHaveTextContent('app.filterEmpty.noApps')
  } finally {
    focusManager.setFocused(undefined)
    vi.useRealTimers()
  }
})

it('does not poll Chatbot favorites while collaboration is enabled', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  try {
    await setup('?category=chat', { features: { workflow_collaboration_enabled: true } })
    const reads = api.starred.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(30_000))
    expect(api.starred).toHaveBeenCalledTimes(reads)
  } finally {
    vi.useRealTimers()
  }
})

it('combines real creator and tag selections with URL filters for both catalogs', async () => {
  const { user } = await setup('?keywords=sales&category=workflow')
  const scrollTo = vi.fn()
  catalog().scrollTo = scrollTo
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))
  await user.click(await screen.findByRole('option', { name: /Alice/ }))
  await user.keyboard('{Escape}')
  await openTagFilter(user)
  const filters = {
    page: 1,
    name: 'sales',
    sort_by: 'last_modified',
    tag_ids: ['tag-1'],
    creator_ids: ['creator-1'],
    mode: 'workflow',
  }
  await waitFor(() =>
    expect(api.apps).toHaveBeenLastCalledWith({ query: { ...filters, limit: 30 } }),
  )
  expect(api.starred).toHaveBeenLastCalledWith({ query: { ...filters, limit: 100 } })
  expect(scrollTo).toHaveBeenCalledWith({ top: 0 })
})

it('restores creator and tag filters from the URL for both catalogs', async () => {
  await setup(
    '?creatorIDs=creator-1&tagIDs=tag-1&category=workflow&keywords=sales&sort_by=earliest_created',
  )
  const filters = {
    page: 1,
    name: 'sales',
    sort_by: 'earliest_created',
    creator_ids: ['creator-1'],
    tag_ids: ['tag-1'],
    mode: 'workflow',
  }
  expect(api.apps).toHaveBeenLastCalledWith({ query: { ...filters, limit: 30 } })
  expect(api.starred).toHaveBeenLastCalledWith({ query: { ...filters, limit: 100 } })
  expect(screen.getByRole('combobox', { name: 'Research' })).toHaveTextContent('Research')
})

it('retains selected creators and tags through the workflow return link', async () => {
  const { user, onUrlUpdate, showDetail, showList } = await setup('?category=workflow')
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))
  await user.click(await screen.findByRole('option', { name: /Alice/ }))
  await user.keyboard('{Escape}')
  await openTagFilter(user)
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('tagIDs')).toBe('tag-1'),
  )

  await showDetail()
  const href = screen.getByRole('link', { name: 'navigation.menus.apps' }).getAttribute('href')!
  const params = new URLSearchParams(href.split('?')[1])
  expect(params.get('creatorIDs')).toBe('creator-1')
  expect(params.get('tagIDs')).toBe('tag-1')
  expect(params.get('category')).toBe('workflow')

  await showList(href)
  expect(screen.getByRole('combobox', { name: 'Research' })).toBeInTheDocument()
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))
  expect(await screen.findByRole('option', { name: /Alice/ })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  expect(api.apps).toHaveBeenLastCalledWith({
    query: expect.objectContaining({
      creator_ids: ['creator-1'],
      tag_ids: ['tag-1'],
      mode: 'workflow',
    }),
  })
})

it('does not restore cleared creator and tag filters when returning from a workflow', async () => {
  const { user, onUrlUpdate, showDetail, showList } = await setup(
    '?creatorIDs=creator-1&tagIDs=tag-1',
  )
  await user.click(screen.getByRole('button', { name: 'app.studio.filters.reset' }))
  await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
  await waitFor(() => expect(onUrlUpdate.mock.lastCall?.[0].searchParams.toString()).toBe(''))
  await showDetail()
  expect(screen.getByRole('link', { name: 'navigation.menus.apps' })).toHaveAttribute(
    'href',
    '/apps',
  )
  await showList('/apps')
  expect(screen.queryByRole('button', { name: 'app.studio.filters.reset' })).not.toBeInTheDocument()
  expect(screen.getByRole('combobox', { name: 'common.tag.placeholder' })).toBeInTheDocument()
  expect(api.apps).toHaveBeenLastCalledWith({
    query: expect.not.objectContaining({
      creator_ids: expect.anything(),
      tag_ids: expect.anything(),
    }),
  })
})

it('keeps previous main and starred cards while search resolves and announces empty results afterwards', async () => {
  api.starred.mockResolvedValue(page([app({ id: 'starred', name: 'Starred app' })]))
  const { user } = await setup()
  const main = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
  const starred = createDeferred<Awaited<ReturnType<typeof api.starred>>>()
  api.apps.mockReturnValue(main.promise)
  api.starred.mockReturnValue(starred.promise)
  await user.type(search(), 'missing')
  await waitFor(() =>
    expect(api.apps).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ name: 'missing' }),
    }),
  )
  expect(screen.getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Starred app' })).toBeInTheDocument()
  expect(emptyStatus()).toBeEmptyDOMElement()
  await act(async () => {
    main.resolve(page([]))
    starred.resolve(page([]))
  })
  await waitFor(() => expect(emptyStatus()).toHaveTextContent('app.filterEmpty.noApps'))
  expect(screen.queryByRole('link', { name: 'Chat app' })).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Starred app' })).not.toBeInTheDocument()
})

it.each([
  { name: 'the default view', searchParams: '' },
  {
    name: 'a filtered address',
    searchParams:
      '?category=workflow&keywords=chat&tagIDs=tag-1&creatorIDs=creator-1&sort_by=recently_created&published=unpublished',
  },
])('shows what the route requested for $name without asking again', async ({ searchParams }) => {
  const queryClient = createConsoleQueryClient()
  await Promise.all(
    getStudioRouteQueries(new URLSearchParams(searchParams)).map((query) =>
      prefetchQuery(queryClient, query, {}),
    ),
  )

  await setup(searchParams, { queryClient, waitForResults: false })

  expect(screen.getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
  expect(api.apps).toHaveBeenCalledOnce()
  expect(api.starred).toHaveBeenCalledOnce()
})

it('keeps the apps when only the starred apps fail to load', async () => {
  api.starred.mockRejectedValue(new Error('Unavailable'))
  await setup()

  expect(screen.getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
})

it('shows the starred apps when their request fails once after the apps load', async () => {
  let fail!: (error: Error) => void
  api.starred
    .mockReturnValueOnce(
      new Promise((_, reject) => {
        fail = reject
      }),
    )
    .mockResolvedValue(page([app({ id: 'starred', name: 'Starred app' })]))
  const { queryClient } = await setup('', { waitForResults: false })
  await waitFor(() =>
    expect(queryClient.isFetching({ queryKey: consoleQuery.apps.get.key() })).toBe(0),
  )

  await act(async () => fail(new Error('Unavailable')))

  expect(await screen.findByRole('list', { name: 'app.studio.starred' })).toBeInTheDocument()
})

it('keeps a settled empty announcement during background refresh', async () => {
  api.apps.mockResolvedValue(page([]))
  const { queryClient } = await setup('?keywords=missing')
  api.apps.mockReturnValue(createDeferred<Awaited<ReturnType<typeof api.apps>>>().promise)
  act(() => {
    void queryClient.invalidateQueries({ queryKey: consoleQuery.apps.get.key() })
  })
  await waitFor(() => expect(api.apps).toHaveBeenCalledTimes(2))
  expect(emptyStatus()).toHaveTextContent('app.filterEmpty.noApps')
})

it('clears search in the URL and restores the unfiltered catalog', async () => {
  api.apps.mockImplementation(async ({ query }: Parameters<typeof api.apps>[0] = {}) =>
    page(query?.name ? [] : apps),
  )
  const { user, onUrlUpdate } = await setup('?keywords=missing')
  await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
  expect(search()).toHaveValue('')
  await waitFor(() =>
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('keywords')).toBe(false),
  )
  expect(await screen.findByRole('link', { name: 'Chat app' })).toBeInTheDocument()
})

it.each([
  ['workflow', 'app.types.workflow'],
  ['advanced-chat', 'app.types.advanced'],
  ['chat', 'app.types.chatbot'],
  ['agent-chat', 'app.types.agent'],
  ['completion', 'app.newApp.completeApp'],
])('synchronizes the %s category with URL and service queries', async (mode, label) => {
  const { user, onUrlUpdate } = await setup()
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
  await user.click(await screen.findByRole('option', { name: label }))
  await waitFor(() =>
    expect(api.apps).toHaveBeenLastCalledWith({ query: expect.objectContaining({ mode }) }),
  )
  expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('category')).toBe(mode)
})

it('clears category selection back to all apps', async () => {
  const { user, onUrlUpdate } = await setup('?category=workflow')
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
  expect(screen.getByRole('option', { name: 'app.types.workflow' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await user.click(screen.getByRole('option', { name: 'app.types.all' }))
  await waitFor(() =>
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('category')).toBe(false),
  )
  expect(api.apps).toHaveBeenLastCalledWith({
    query: expect.not.objectContaining({ mode: expect.anything() }),
  })
})

it('filters to unpublished apps', async () => {
  const { user, onUrlUpdate } = await setup()
  const unpublished = screen.getByRole('checkbox', { name: 'workflow.common.unpublished' })
  expect(unpublished).not.toBeChecked()

  await user.click(unpublished)
  await waitFor(() =>
    expect(api.apps).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ published: false }),
    }),
  )
  expect(api.starred).toHaveBeenLastCalledWith({
    query: expect.objectContaining({ published: false }),
  })
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('published')).toBe('unpublished')
  expect(unpublished).toBeChecked()
})

it('clears the unpublished filter back to all apps', async () => {
  const { user, onUrlUpdate } = await setup('?published=unpublished')
  const unpublished = screen.getByRole('checkbox', { name: 'workflow.common.unpublished' })
  expect(unpublished).toBeChecked()

  await user.click(unpublished)
  await waitFor(() =>
    expect(api.apps).toHaveBeenLastCalledWith({
      query: expect.not.objectContaining({ published: expect.anything() }),
    }),
  )
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.has('published')).toBe(false)
  expect(unpublished).not.toBeChecked()
})

it('ignores an incompatible publish filter in a direct link and on the next category change', async () => {
  const { user, onUrlUpdate } = await setup('?category=chat&published=unpublished')
  expect(
    screen.queryByRole('checkbox', { name: 'workflow.common.unpublished' }),
  ).not.toBeInTheDocument()
  expect(api.apps).toHaveBeenLastCalledWith({
    query: expect.not.objectContaining({ published: expect.anything() }),
  })
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
  await user.click(await screen.findByRole('option', { name: 'app.types.workflow' }))
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('category')).toBe('workflow'),
  )
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.has('published')).toBe(false)
  expect(screen.getByRole('checkbox', { name: 'workflow.common.unpublished' })).not.toBeChecked()
})

it('drops the publish status filter when switching to a non-versioned category', async () => {
  const { user, onUrlUpdate } = await setup('?published=unpublished')
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
  await user.click(await screen.findByRole('option', { name: 'app.types.chatbot' }))
  await waitFor(() =>
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('published')).toBe(false),
  )
})

it('ignores unsupported categories from the URL', async () => {
  await setup('?category=channel')
  expect(api.apps).toHaveBeenCalledWith({
    query: expect.not.objectContaining({ mode: expect.anything() }),
  })
})

it.each([
  ['earliest_created', 'earliest_created', 'app.studio.sort.earliestCreated'],
  ['invalid', 'last_modified', 'app.studio.sort.lastModified'],
])('resolves URL sort %s for the control and query', async (value, expected, label) => {
  await setup(`?sort_by=${value}`)
  expect(screen.getByRole('combobox', { name: 'app.studio.sort.sortBy' })).toHaveTextContent(label)
  expect(api.apps).toHaveBeenCalledWith({ query: expect.objectContaining({ sort_by: expected }) })
})

it('changes sorting without losing filters and resets catalog scroll', async () => {
  const { user, onUrlUpdate } = await setup('?category=workflow&keywords=sales')
  const scrollTo = vi.fn()
  catalog().scrollTo = scrollTo
  await user.click(screen.getByRole('combobox', { name: 'app.studio.sort.sortBy' }))
  await user.click(screen.getByRole('option', { name: 'app.studio.sort.recentlyCreated' }))
  await waitFor(() =>
    expect(api.apps).toHaveBeenLastCalledWith({
      query: expect.objectContaining({
        sort_by: 'recently_created',
        mode: 'workflow',
        name: 'sales',
      }),
    }),
  )
  const params = onUrlUpdate.mock.calls.at(-1)?.[0].searchParams
  expect(params?.get('category')).toBe('workflow')
  expect(params?.get('keywords')).toBe('sales')
  expect(params?.get('sort_by')).toBe('recently_created')
  expect(scrollTo).toHaveBeenCalledWith({ top: 0 })
  await user.click(screen.getByRole('combobox', { name: 'app.studio.sort.sortBy' }))
  await user.click(screen.getByRole('option', { name: 'app.studio.sort.lastModified' }))
  await waitFor(() =>
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('sort_by')).toBe(false),
  )
})

// URL and history behavior of these dialogs is covered in Browser Mode by
// app-creation-url.browser.spec.tsx.
it('opens the real template creation dialog from the menu', async () => {
  const { user, onUrlUpdate } = await setup()
  await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
  await user.click(await screen.findByRole('menuitem', { name: /app.newApp.startFromTemplate/ }))
  expect(
    await screen.findByRole('dialog', { name: 'app.newApp.startFromTemplate' }),
  ).toBeInTheDocument()
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('create')).toBe('template')
})

it('opens and closes the real import dialog from the menu without a URL', async () => {
  const { user, onUrlUpdate } = await setup()
  await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
  await user.click(await screen.findByRole('menuitem', { name: /app.importApp/ }))
  const dialog = await screen.findByRole('dialog', { name: 'app.importApp' })
  await user.click(within(dialog).getByRole('button', { name: /^(Close|common.operation.close)$/ }))
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
  expect(onUrlUpdate).not.toHaveBeenCalled()
})

it.each([
  ['', 'app.types.advanced'],
  ['?category=workflow', 'app.types.workflow'],
])(
  'opens blank creation over the list with the default type for %s',
  async (searchParams, appType) => {
    const { user, onUrlUpdate } = await setup(searchParams)
    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
    await user.click(await screen.findByRole('menuitem', { name: /app.newApp.startFromBlank/ }))
    const dialog = await screen.findByRole('dialog', { name: 'app.newApp.startFromBlank' })
    expect(within(dialog).getByRole('heading', { name: appType, level: 4 })).toBeInTheDocument()
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('create')).toBe('blank')
    expect(testNavigation.router.push).not.toHaveBeenCalled()
    expect(screen.getByRole('link', { name: 'Chat app', hidden: true })).toBeInTheDocument()
  },
)

it('opens blank creation from the first empty state', async () => {
  api.apps.mockResolvedValue(page([]))
  const { user } = await setup()
  await user.click(screen.getByRole('button', { name: /app.newApp.startFromBlank/ }))
  const dialog = await screen.findByRole('dialog', { name: 'app.newApp.startFromBlank' })
  expect(within(dialog).getByRole('textbox', { name: 'app.newApp.name' })).toBeInTheDocument()
})

it('opens DSL import with the file dropped on the app list', async () => {
  await setup()
  const file = new File(
    ['version: 0.1.0\nkind: app\napp:\n  name: Imported app\n  mode: chat'],
    'example.yml',
    { type: 'application/yaml' },
  )
  fireEvent.drop(catalog(), { dataTransfer: { files: [file], types: ['Files'] } })
  const dialog = await screen.findByRole('dialog', { name: 'app.importApp' })
  expect(within(dialog).getByText('example.yml')).toBeInTheDocument()
})

describe('dropping files that cannot be imported', () => {
  const yml = (name: string) =>
    new File(['version: 0.1.0\nkind: app'], name, { type: 'application/yaml' })
  const drop = (files: File[]) =>
    fireEvent.drop(catalog(), { dataTransfer: { files, types: ['Files'] } })

  beforeEach(async () => {
    // Load the lazy import dialog up front so its absence is not just a pending chunk.
    await import('@/features/app-creation/dsl-dialog')
    render(<AppToaster timeout={0} />)
  })
  afterEach(() => toast.dismiss())

  it('reports an unsupported file type without opening the import dialog', async () => {
    await setup()

    drop([new File(['x'], 'notes.txt', { type: 'text/plain' })])

    expect(
      await screen.findByText('app.dslUploader.invalidFileType:{"types":".yaml, .yml, .ifpkg"}'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'app.importApp' })).not.toBeInTheDocument()
  })

  it('reports a multi-file drop without opening the import dialog', async () => {
    await setup()

    drop([yml('first.yml'), yml('second.yml')])

    expect(
      await screen.findByText('datasetCreation.stepOne.uploader.validation.count'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'app.importApp' })).not.toBeInTheDocument()
  })

  it('ignores a dropped DSL file without workspace creation permission', async () => {
    await setup('', { workspacePermissionKeys: [] })
    const files = [yml('example.yml')]

    fireEvent.dragEnter(catalog(), { dataTransfer: { files, types: ['Files'] } })
    expect(catalog().closest('[data-dragging]')).toBeNull()
    drop(files)

    expect(screen.queryByRole('dialog', { name: 'app.importApp' })).not.toBeInTheDocument()
  })
})

it('opens real tag management from the list filter', async () => {
  const { user } = await setup()
  await user.click(screen.getByRole('combobox', { name: 'common.tag.placeholder' }))
  await user.click(screen.getByRole('button', { name: 'common.tag.manageTags' }))
  const dialog = await screen.findByRole('dialog', { name: 'common.tag.manageTags' })
  expect(within(dialog).getByRole('textbox', { name: 'common.tag.addNew' })).toBeInTheDocument()
})

it('does not paginate repeatedly while a page is pending or after the last page', async () => {
  const next = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
  api.apps.mockResolvedValueOnce(page(apps, 1, true)).mockReturnValue(next.promise)
  await setup()
  intersect(false)
  expect(api.apps).toHaveBeenCalledTimes(1)
  intersect()
  await waitFor(() => expect(api.apps).toHaveBeenCalledTimes(2))
  intersect()
  expect(api.apps).toHaveBeenCalledTimes(2)
  await act(async () => next.resolve(page([app({ id: 'app-3', name: 'Third app' })], 2)))
  expect(await screen.findByRole('link', { name: 'Third app' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
  expect(api.apps).toHaveBeenLastCalledWith({ query: expect.objectContaining({ page: 2 }) })
  intersect()
  expect(api.apps).toHaveBeenCalledTimes(2)
})

it('does not paginate previous results while a changed filter is pending', async () => {
  api.apps
    .mockResolvedValueOnce(page(apps, 1, true))
    .mockReturnValue(createDeferred<Awaited<ReturnType<typeof api.apps>>>().promise)
  const { user } = await setup()
  await openTagFilter(user)
  await waitFor(() => expect(api.apps).toHaveBeenCalledTimes(2))
  intersect()
  expect(api.apps).toHaveBeenCalledTimes(2)
  expect(api.apps).toHaveBeenLastCalledWith({
    query: expect.objectContaining({ page: 1, tag_ids: ['tag-1'] }),
  })
})

it('keeps the main catalog available when starred apps fail to load', async () => {
  api.starred.mockRejectedValue(new Error('Starred request failed'))
  await setup()
  expect(await screen.findByRole('link', { name: 'Chat app' })).toBeInTheDocument()
  expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()
})

it('preserves loaded cards and retries a failed next page', async () => {
  api.apps
    .mockResolvedValueOnce(page(apps, 1, true))
    .mockRejectedValueOnce(new Error('Page failed'))
    .mockResolvedValue(page([app({ id: 'app-3', name: 'Third app' })], 2))
  const { user } = await setup()
  intersect()
  const retry = await screen.findByRole('button', { name: 'common.operation.retry' })
  expect(screen.getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
  await user.click(retry)
  expect(await screen.findByRole('link', { name: 'Third app' })).toBeInTheDocument()
  expect(api.apps).toHaveBeenCalledTimes(3)
  expect(api.apps).toHaveBeenLastCalledWith({ query: expect.objectContaining({ page: 2 }) })
})

it('opens only the first real app action menu for the manage-app tour', async () => {
  await setup(
    '',
    {},
    { activeTaskId: 'studio', activeGuideGroup: 'studioWithApps', activeGuideIndex: 1 },
  )
  const menus = screen.getAllByRole('menu', { hidden: true })
  expect(menus).toHaveLength(1)
  expect(
    within(menus[0]!).getByRole('menuitem', { name: 'app.editApp', hidden: true }),
  ).toBeInTheDocument()
})

it('opens the create walkthrough after resolving the guide group', async () => {
  await setup('', {}, { activeTaskId: 'studio', activeGuideIndex: 0 })
  const menu = await screen.findByRole('menu', { hidden: true })
  expect(
    within(menu).getByRole('menuitem', { name: /app.newApp.startFromBlank/, hidden: true }),
  ).toBeInTheDocument()
})

async function openDeleteDialog(user: ReturnType<typeof userEvent.setup>, appName = 'Chat app') {
  const card = screen.getByRole('link', { name: appName }).closest('li')!
  await user.click(within(card).getByRole('button', { name: /common\.operation\.moreActionsFor/ }))
  await user.click(await screen.findByRole('menuitem', { name: 'common.operation.delete' }))
  return screen.findByRole('textbox')
}

it('clears the failed deletion and confirmation name when reopening the catalog dialog', async () => {
  api.apps.mockResolvedValue(page([app({ permission_keys: [AppACLPermission.Delete] })]))
  api.delete.mockRejectedValueOnce(new Error('Delete failed'))
  const { user } = await setup()
  await user.type(await openDeleteDialog(user), 'Chat app')
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Delete failed')
  await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(await openDeleteDialog(user)).toHaveValue('')
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'common.operation.confirm' })).toBeDisabled()
})

it('retains a failed catalog deletion for retry and closes after success', async () => {
  api.apps.mockResolvedValue(page([app({ permission_keys: [AppACLPermission.Delete] })]))
  api.delete.mockRejectedValueOnce(new Error('Delete failed'))
  const { user } = await setup()
  await user.type(await openDeleteDialog(user), 'Chat app')
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Delete failed')
  expect(screen.getByRole('textbox')).toHaveValue('Chat app')
  expect(api.delete).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
  api.apps.mockResolvedValue(page([]))
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(api.delete).toHaveBeenCalledTimes(2)
})

it('keeps the confirmation name stable and blocks dismissal while catalog deletion is pending', async () => {
  const target = app({ permission_keys: [AppACLPermission.Delete] })
  api.apps.mockResolvedValue(page([target]))
  const pending = createDeferred<void>()
  api.delete.mockReturnValueOnce(pending.promise)
  const { user, queryClient } = await setup()
  await openDeleteDialog(user)
  await user.click(screen.getByRole('button', { name: 'common.operation.fill' }))
  api.apps.mockResolvedValue(page([{ ...target, name: 'Renamed elsewhere' }]))
  await act(async () => queryClient.invalidateQueries({ queryKey: consoleQuery.apps.get.key() }))
  expect(screen.getByRole('textbox')).toHaveValue('Chat app')
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() => expect(api.delete).toHaveBeenCalledOnce())
  expect(screen.getByRole('textbox')).toHaveAttribute('readonly')
  expect(screen.getByRole('button', { name: 'common.operation.fill' })).toBeDisabled()
  await user.keyboard('{Escape}')
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  api.apps.mockResolvedValue(page([]))
  await act(async () => pending.resolve())
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
})

it('requires the exact app name and supports autofill before deleting from the catalog', async () => {
  api.apps.mockResolvedValue(page([app({ permission_keys: [AppACLPermission.Delete] })]))
  const { user } = await setup()
  const input = await openDeleteDialog(user)
  await user.type(input, 'Chat')
  expect(screen.getByRole('button', { name: 'common.operation.confirm' })).toBeDisabled()
  await user.keyboard('{Enter}')
  expect(api.delete).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'common.operation.fill' }))
  expect(input).toHaveValue('Chat app')
  api.apps.mockResolvedValue(page([]))
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(api.delete).toHaveBeenCalledExactlyOnceWith({ params: { app_id: 'app-1' } })
})

it('optimistically promotes a starred app across sections on first frame and rolls back on failure', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const first = app({ id: 'app-1', name: 'Chat app', is_starred: false })
    const second = app({ id: 'app-2', name: 'Workflow app', mode: 'workflow', is_starred: false })
    api.apps.mockResolvedValue(page([first, second]))
    api.starred.mockResolvedValue(page([]))
    const pendingStar = createDeferred<{ result: 'success' }>()
    api.star.mockReturnValueOnce(pendingStar.promise)

    const { user } = await setup()
    expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()

    const allAppsList = screen.getByRole('list', { name: 'app.studio.allApps' })
    const starButton = within(allAppsList).getByRole('button', {
      name: 'app.studio.starApp: Chat app',
    })
    expect(starButton).toHaveAttribute('aria-pressed', 'false')

    await user.click(starButton)

    await waitFor(() => {
      expect(starButton).toHaveAttribute('aria-pressed', 'true')
      const starredList = screen.getByRole('list', { name: 'app.studio.starred' })
      expect(within(starredList).getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
      expect(
        within(starredList).getByRole('button', { name: 'app.studio.starApp: Chat app' }),
      ).toHaveAttribute('aria-pressed', 'true')
    })

    await act(async () => {
      pendingStar.reject(new Error('Star failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Star failed'))
    expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()
    expect(starButton).toHaveAttribute('aria-pressed', 'false')
  } finally {
    errorToast.mockRestore()
  }
})

it('optimistically removes an unstarred app from starred list and still reports toast & rolls back on error after unmount', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const starredApp = app({ id: 'app-1', name: 'Chat app', is_starred: true })
    const otherApp = app({ id: 'app-2', name: 'Workflow app', mode: 'workflow', is_starred: false })
    api.apps.mockResolvedValue(page([starredApp, otherApp]))
    api.starred.mockResolvedValue(page([starredApp]))
    const pendingUnstar = createDeferred<{ result: 'success' }>()
    api.unstar.mockReturnValueOnce(pendingUnstar.promise)

    const { user } = await setup()
    const starredList = screen.getByRole('list', { name: 'app.studio.starred' })
    const allAppsList = screen.getByRole('list', { name: 'app.studio.allApps' })
    const starredCardButton = within(starredList).getByRole('button', {
      name: 'app.studio.starApp: Chat app',
    })
    const allAppsCardButton = within(allAppsList).getByRole('button', {
      name: 'app.studio.starApp: Chat app',
    })

    await user.click(starredCardButton)

    await waitFor(() => {
      expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()
      expect(allAppsCardButton).toHaveAttribute('aria-pressed', 'false')
    })

    await act(async () => {
      pendingUnstar.reject(new Error('Unstar failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Unstar failed'))
    const restoredStarredList = screen.getByRole('list', { name: 'app.studio.starred' })
    expect(within(restoredStarredList).getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
    expect(allAppsCardButton).toHaveAttribute('aria-pressed', 'true')
  } finally {
    errorToast.mockRestore()
  }
})

it('completes a new filtered catalog load cleanly when a pending star mutation fails', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const chatApp = app({ id: 'app-1', name: 'Chat app', mode: 'chat', is_starred: false })
    const workflowApp = app({
      id: 'app-2',
      name: 'Workflow app',
      mode: 'workflow',
      is_starred: false,
    })
    api.apps.mockResolvedValueOnce(page([chatApp]))
    api.starred.mockResolvedValueOnce(page([]))
    const pendingStar = createDeferred<{ result: 'success' }>()
    api.star.mockReturnValueOnce(pendingStar.promise)

    const { user } = await setup()
    const starButton = screen.getByRole('button', { name: 'app.studio.starApp: Chat app' })
    await user.click(starButton)
    await waitFor(() => expect(api.star).toHaveBeenCalledOnce())

    const pendingFilteredApps = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
    const pendingFilteredStarred = createDeferred<Awaited<ReturnType<typeof api.starred>>>()
    api.apps.mockReturnValueOnce(pendingFilteredApps.promise)
    api.starred.mockReturnValueOnce(pendingFilteredStarred.promise)

    await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
    await user.click(await screen.findByRole('option', { name: 'app.types.workflow' }))
    await waitFor(() =>
      expect(api.apps).toHaveBeenLastCalledWith({
        query: expect.objectContaining({ mode: 'workflow' }),
      }),
    )

    await act(async () => {
      pendingStar.reject(new Error('Star failed'))
    })
    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Star failed'))

    await act(async () => {
      pendingFilteredApps.resolve(page([workflowApp]))
      pendingFilteredStarred.resolve(page([]))
    })

    expect(await screen.findByRole('link', { name: 'Workflow app' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Chat app' })).not.toBeInTheDocument()
  } finally {
    errorToast.mockRestore()
  }
})

it('restores committed starred state when unstar from Starred and star from All Apps both fail', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const starredApp = app({ id: 'app-1', name: 'Chat app', is_starred: true })
    const otherApp = app({ id: 'app-2', name: 'Workflow app', mode: 'workflow', is_starred: false })
    api.apps.mockResolvedValue(page([starredApp, otherApp]))
    api.starred.mockResolvedValue(page([starredApp]))
    const pendingUnstar = createDeferred<{ result: 'success' }>()
    const pendingStar = createDeferred<{ result: 'success' }>()
    api.unstar.mockReturnValueOnce(pendingUnstar.promise)
    api.star.mockReturnValueOnce(pendingStar.promise)

    const { user } = await setup()
    const starredList = screen.getByRole('list', { name: 'app.studio.starred' })
    const allAppsList = screen.getByRole('list', { name: 'app.studio.allApps' })
    const starredCardButton = within(starredList).getByRole('button', {
      name: 'app.studio.starApp: Chat app',
    })
    const allAppsCardButton = within(allAppsList).getByRole('button', {
      name: 'app.studio.starApp: Chat app',
    })

    // Unstar from the Starred section, then immediately star from All Apps while unstar is pending.
    await user.click(starredCardButton)
    await waitFor(() => {
      expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()
      expect(allAppsCardButton).toHaveAttribute('aria-pressed', 'false')
    })

    await user.click(allAppsCardButton)
    await waitFor(() => {
      expect(allAppsCardButton).toHaveAttribute('aria-pressed', 'true')
      expect(
        within(screen.getByRole('list', { name: 'app.studio.starred' })).getByRole('link', {
          name: 'Chat app',
        }),
      ).toBeInTheDocument()
    })

    // Both requests fail: the committed starred state must be preserved in both sections.
    await act(async () => {
      pendingUnstar.reject(new Error('Unstar failed'))
      pendingStar.reject(new Error('Star failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledTimes(2))
    const restoredStarredList = screen.getByRole('list', { name: 'app.studio.starred' })
    expect(within(restoredStarredList).getByRole('link', { name: 'Chat app' })).toBeInTheDocument()
    expect(allAppsCardButton).toHaveAttribute('aria-pressed', 'true')
  } finally {
    errorToast.mockRestore()
  }
})

it('does not prematurely refetch shared lists and wipe app B optimistic star when app A resolves first', async () => {
  const appA = app({ id: 'app-1', name: 'Chat app', is_starred: false })
  const appB = app({ id: 'app-2', name: 'Workflow app', mode: 'workflow', is_starred: false })
  api.apps.mockResolvedValue(page([appA, appB]))
  api.starred.mockResolvedValue(page([]))
  const pendingStarA = createDeferred<{ result: 'success' }>()
  const pendingStarB = createDeferred<{ result: 'success' }>()
  api.star.mockReturnValueOnce(pendingStarA.promise).mockReturnValueOnce(pendingStarB.promise)

  const { user } = await setup()
  const allAppsList = screen.getByRole('list', { name: 'app.studio.allApps' })
  const starButtonA = within(allAppsList).getByRole('button', {
    name: 'app.studio.starApp: Chat app',
  })
  const starButtonB = within(allAppsList).getByRole('button', {
    name: 'app.studio.starApp: Workflow app',
  })

  await user.click(starButtonA)
  await user.click(starButtonB)

  await waitFor(() => {
    expect(starButtonA).toHaveAttribute('aria-pressed', 'true')
    expect(starButtonB).toHaveAttribute('aria-pressed', 'true')
  })

  api.apps.mockClear()
  api.starred.mockClear()
  const serverStarredA = app({ id: 'app-1', name: 'Chat app', is_starred: true })
  const serverStarredB = app({
    id: 'app-2',
    name: 'Workflow app',
    mode: 'workflow',
    is_starred: true,
  })

  // A settles first while B is still pending: shared-list refetches must wait for B.
  await act(async () => {
    pendingStarA.resolve({ result: 'success' })
  })
  expect(api.apps).not.toHaveBeenCalled()
  expect(api.starred).not.toHaveBeenCalled()
  expect(starButtonB).toHaveAttribute('aria-pressed', 'true')
  expect(
    within(screen.getByRole('list', { name: 'app.studio.starred' })).getByRole('link', {
      name: 'Workflow app',
    }),
  ).toBeInTheDocument()

  api.apps.mockResolvedValue(page([serverStarredA, serverStarredB]))
  api.starred.mockResolvedValue(page([serverStarredA, serverStarredB]))
  await act(async () => {
    pendingStarB.resolve({ result: 'success' })
  })

  await waitFor(() => {
    expect(api.apps).toHaveBeenCalledTimes(1)
    expect(api.starred).toHaveBeenCalledTimes(1)
  })
  expect(starButtonA).toHaveAttribute('aria-pressed', 'true')
  expect(starButtonB).toHaveAttribute('aria-pressed', 'true')
})

it('lets a newer unstar from the Starred card supersede a still-pending star from All Apps', async () => {
  const unstarredApp = app({ id: 'app-1', name: 'Chat app', is_starred: false })
  const otherApp = app({ id: 'app-2', name: 'Workflow app', mode: 'workflow', is_starred: false })
  api.apps.mockResolvedValue(page([unstarredApp, otherApp]))
  api.starred.mockResolvedValue(page([]))
  const pendingStar = createDeferred<{ result: 'success' }>()
  const pendingUnstar = createDeferred<{ result: 'success' }>()
  api.star.mockReturnValueOnce(pendingStar.promise)
  api.unstar.mockReturnValueOnce(pendingUnstar.promise)

  const { user } = await setup()
  const allAppsList = screen.getByRole('list', { name: 'app.studio.allApps' })
  const allAppsStarButton = within(allAppsList).getByRole('button', {
    name: 'app.studio.starApp: Chat app',
  })
  expect(allAppsStarButton).toHaveAttribute('aria-pressed', 'false')

  await user.click(allAppsStarButton)

  await waitFor(() => {
    expect(allAppsStarButton).toHaveAttribute('aria-pressed', 'true')
    expect(
      within(screen.getByRole('list', { name: 'app.studio.starred' })).getByRole('button', {
        name: 'app.studio.starApp: Chat app',
      }),
    ).toHaveAttribute('aria-pressed', 'true')
  })

  const starredCardButton = within(
    screen.getByRole('list', { name: 'app.studio.starred' }),
  ).getByRole('button', {
    name: 'app.studio.starApp: Chat app',
  })
  await user.click(starredCardButton)

  await waitFor(() => {
    expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()
    expect(allAppsStarButton).toHaveAttribute('aria-pressed', 'false')
    expect(allAppsStarButton).not.toBeDisabled()
  })

  api.apps.mockClear()
  api.starred.mockClear()
  await act(async () => {
    pendingStar.resolve({ result: 'success' })
  })
  expect(api.apps).not.toHaveBeenCalled()
  expect(api.starred).not.toHaveBeenCalled()
  expect(allAppsStarButton).toHaveAttribute('aria-pressed', 'false')

  await act(async () => {
    pendingUnstar.resolve({ result: 'success' })
  })
  await waitFor(() => {
    expect(api.apps).toHaveBeenCalledTimes(1)
    expect(api.starred).toHaveBeenCalledTimes(1)
  })
  expect(allAppsStarButton).toHaveAttribute('aria-pressed', 'false')
  expect(screen.queryByRole('list', { name: 'app.studio.starred' })).not.toBeInTheDocument()
})
