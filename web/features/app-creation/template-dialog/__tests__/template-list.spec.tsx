import type { Import } from '@dify/contracts/api/console/apps/types.gen'
import type {
  GetExploreAppsResponse,
  RecommendedAppDetailResponse,
  RecommendedAppResponse,
} from '@dify/contracts/api/console/explore/types.gen'
import type { ComponentProps, ReactNode } from 'react'
import { Dialog, DialogPopup, DialogPortal } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import Apps from '../template-list'

const testNavigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)

const { request, locale, toast, checkDependencies, getRedirectionPath, trackCreateApp } =
  vi.hoisted(() => ({
    request: vi.fn(),
    locale: { value: 'en-US' },
    toast: { success: vi.fn(), error: vi.fn() },
    checkDependencies: vi.fn(),
    getRedirectionPath: vi.fn(() => '/created-app'),
    trackCreateApp: vi.fn(),
  }))
const agentPermissions = vi.hoisted(() => ({ canImport: false }))
vi.mock('@/service/base', () => ({ request }))
vi.mock('@/context/permission-state', async (importOriginal) => {
  const { atom } = await import('jotai')
  return {
    ...(await importOriginal<typeof import('@/context/permission-state')>()),
    canImportAgentsAtom: atom(() => agentPermissions.canImport),
  }
})
vi.mock('@/app/components/explore/try-app', async () => {
  const { Dialog, DialogPopup, DialogPortal } = await import('@langgenius/dify-ui/dialog')
  return {
    default: ({
      handle,
      onCreate,
    }: ComponentProps<typeof import('@/app/components/explore/try-app').default>) => (
      <Dialog<RecommendedAppResponse> handle={handle} disablePointerDismissal>
        {({ payload }) =>
          payload && (
            <DialogPortal>
              <DialogPopup>
                <section aria-label={`Preview ${payload.app?.name}`}>
                  <button type="button" onClick={() => onCreate(payload)}>
                    Create from preview
                  </button>
                </section>
              </DialogPopup>
            </DialogPortal>
          )
        }
      </Dialog>
    ),
  }
})
vi.mock('#i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#i18n')>()),
  useLocale: () => locale.value,
}))
vi.mock('@/app/notifications', () => ({ toast }))
vi.mock('@/app/components/workflow/plugin-dependency/hooks', () => ({
  usePluginDependencies: () => ({ handleCheckPluginDependencies: checkDependencies }),
}))
vi.mock('@/utils/app-redirection', () => ({ getRedirectionPath }))
vi.mock('@/utils/create-app-tracking', () => ({ trackCreateApp }))

const createEntry = (
  name: string,
  position: number | null,
  mode = 'chat',
  category = 'Assistant',
): RecommendedAppResponse => ({
  app_id: `catalog-${name}`,
  app: {
    id: `nested-${name}`,
    name,
    mode,
    icon_type: 'emoji',
    icon: '🙂',
    icon_background: '#fff',
    icon_url: null,
  },
  can_trial: false,
  categories: [category],
  description: 'Catalog description',
  position,
})
const catalog: GetExploreAppsResponse = {
  recommended_apps: [
    createEntry('Bravo', 2, 'completion', 'Writing'),
    createEntry('Alpha', null),
    createEntry('Charlie', 1, 'workflow'),
  ],
  categories: ['Writing', 'Empty', 'Assistant'],
}
const detail: RecommendedAppDetailResponse = {
  id: 'catalog-Alpha',
  name: 'Alpha',
  mode: 'chat',
  can_trial: false,
  export_data: 'fresh-dsl',
}
const imported: Import = {
  id: 'import-1',
  status: 'completed',
  app_id: 'created-app',
  app_mode: 'chat',
  permission_keys: ['app.edit'],
}
const catalogKey = (language: string) =>
  consoleQuery.explore.apps.get.queryKey({ input: { query: { language } } })

beforeEach(() => {
  vi.clearAllMocks()
  locale.value = 'en-US'
  agentPermissions.canImport = false
  request.mockImplementation(async (url: string) => {
    const path = new URL(url).pathname.replace('/console/api', '') + new URL(url).search
    if (path.startsWith('/explore/apps?')) return Response.json(catalog)
    if (path === '/explore/apps/catalog-Alpha') return Response.json(detail)
    if (path === '/apps/imports') return Response.json(imported)
    if (path === '/features') return Response.json(createFeaturesFixture())
    throw new Error(`Unexpected request: ${url}`)
  })
})
function InDialog({ children }: { children: ReactNode }) {
  return (
    <Dialog open>
      <DialogPortal>
        <DialogPopup>{children}</DialogPopup>
      </DialogPortal>
    </Dialog>
  )
}
const renderApps = (
  response = catalog,
  permissions = ['app.create_and_management'],
  templateMode?: 'agent',
  onCreated?: () => void,
) => {
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(catalogKey('en-US'), response)
  return render(
    <InDialog>
      <Apps templateMode={templateMode} onCreated={onCreated} />
    </InDialog>,
    {
      queryClient,
      workspacePermissionKeys: permissions,
    },
  )
}
const openFirst = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getAllByRole('button', { name: /^app\.newApp\.useTemplate/ })[0]!)
  return screen.findByRole('dialog')
}

it('opens the creation form for the previewed template and closes the preview', async () => {
  const user = userEvent.setup()
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(catalogKey('en-US'), catalog)
  render(
    <InDialog>
      <Apps />
    </InDialog>,
    {
      queryClient,
      workspacePermissionKeys: ['app.create_and_management'],
      systemFeatures: { deployment_edition: 'CLOUD' },
    },
  )
  await user.click(screen.getAllByRole('button', { name: /^explore\.appCard\.try/ })[0]!)
  expect(await screen.findByRole('region', { name: 'Preview Alpha' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Create from preview' }))

  expect(await screen.findByRole('dialog')).toBeInTheDocument()
  expect(screen.getByPlaceholderText('app.newApp.appNamePlaceholder')).toHaveValue('Alpha')
  expect(
    screen.queryByRole('region', { name: 'Preview Alpha', hidden: true }),
  ).not.toBeInTheDocument()
})

it('reuses the prewarmed canonical locale cache and sorts only the consumer view', () => {
  const { queryClient } = renderApps()
  expect(screen.getAllByTitle(/Alpha|Bravo|Charlie/).map((element) => element.textContent)).toEqual(
    ['Alpha', 'Charlie', 'Bravo'],
  )
  expect(screen.queryByRole('radio', { name: 'Empty' })).not.toBeInTheDocument()
  expect(screen.getByRole('radio', { name: 'Writing' })).toBeInTheDocument()
  expect(request).not.toHaveBeenCalled()
  expect(queryClient.getQueryData(catalogKey('en-US'))).toEqual(catalog)
  expect(catalog.recommended_apps.map((app) => app.app_id)).toEqual([
    'catalog-Bravo',
    'catalog-Alpha',
    'catalog-Charlie',
  ])
})

it('requests a separate locale and falls back from a category absent in the new catalog', async () => {
  const user = userEvent.setup()
  const chinese: GetExploreAppsResponse = {
    recommended_apps: [createEntry('中文', 0)],
    categories: ['Assistant'],
  }
  request.mockImplementation(async () => Response.json(chinese))
  const { rerender, queryClient } = renderApps()
  await user.click(screen.getByRole('radio', { name: 'Writing' }))
  expect(screen.queryByTitle('Alpha')).not.toBeInTheDocument()
  locale.value = 'zh-Hans'
  rerender(
    <InDialog>
      <Apps />
    </InDialog>,
  )
  await screen.findByTitle('中文')
  expect(request).toHaveBeenCalledTimes(1)
  expect(new URL(request.mock.calls[0]![0]).searchParams.get('language')).toBe('zh-Hans')
  expect(queryClient.getQueryData(catalogKey('en-US'))).toEqual(catalog)
  expect(queryClient.getQueryData(catalogKey('zh-Hans'))).toEqual(chinese)
})

it('combines real type selection with debounced case-insensitive search and restores focus on clear', async () => {
  const user = userEvent.setup()
  renderApps()
  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
  await user.click(await screen.findByRole('option', { name: 'app.typeSelector.chatbot' }))
  await user.keyboard('{Escape}')
  expect(screen.getByTitle('Alpha')).toBeInTheDocument()
  expect(screen.queryByTitle('Bravo')).not.toBeInTheDocument()
  const search = screen.getByRole('searchbox')
  await user.type(search, 'ALP')
  await waitFor(() =>
    expect(screen.queryByRole('radio', { name: 'Assistant' })).not.toBeInTheDocument(),
  )
  expect(screen.getByTitle('Alpha')).toBeInTheDocument()
  await user.click(screen.getAllByRole('button', { name: 'common.operation.clear' })[1]!)
  expect(search).toHaveFocus()
  expect(search).toHaveValue('')
  expect(screen.getByRole('radio', { name: 'Assistant' })).toBeInTheDocument()
})

it('keeps new Agent templates out of the App selector and its legacy Agent filter', async () => {
  const user = userEvent.setup()
  renderApps({
    recommended_apps: [
      createEntry('New Agent', 0, 'agent'),
      createEntry('Legacy Agent', 1, 'agent-chat'),
    ],
    categories: ['Assistant'],
  })

  await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.types' }))
  await user.click(await screen.findByRole('option', { name: 'app.typeSelector.agent' }))

  expect(screen.queryByTitle('New Agent')).not.toBeInTheDocument()
  expect(screen.getByTitle('Legacy Agent')).toBeInTheDocument()
})

it('filters new Agent templates by catalog category in the Agent roster template picker', async () => {
  const user = userEvent.setup()
  renderApps(
    {
      recommended_apps: [
        createEntry('Assistant Agent', 0, 'agent'),
        createEntry('Writing Agent', 1, 'agent', 'Writing'),
        createEntry('Legacy Agent', 2, 'agent-chat', 'Legacy'),
      ],
      categories: ['Assistant', 'Writing', 'Legacy'],
    },
    [],
    'agent',
  )

  expect(screen.getByTitle('Assistant Agent')).toBeInTheDocument()
  expect(screen.getByTitle('Writing Agent')).toBeInTheDocument()
  expect(screen.queryByTitle('Legacy Agent')).not.toBeInTheDocument()
  expect(
    screen.queryByRole('combobox', { name: 'app.studio.filters.types' }),
  ).not.toBeInTheDocument()
  expect(screen.getByRole('radio', { name: 'Assistant' })).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: 'Writing' })).toBeInTheDocument()
  expect(screen.queryByRole('radio', { name: 'Legacy' })).not.toBeInTheDocument()
  expect(screen.queryByText('app.newApp.startFromBlank')).not.toBeInTheDocument()

  await user.click(screen.getByRole('radio', { name: 'Writing' }))
  expect(screen.queryByTitle('Assistant Agent')).not.toBeInTheDocument()
  expect(screen.getByTitle('Writing Agent')).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: 'Writing' })).toBeChecked()
})

it('fetches fresh detail by canonical app_id and submits the actual form with an empty initial description', async () => {
  const user = userEvent.setup()
  const { queryClient } = renderApps()
  queryClient.setQueryData(
    consoleQuery.explore.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'catalog-Alpha' } },
    }),
    { ...detail, export_data: 'stale-dsl' },
  )
  await openFirst(user)
  expect(screen.getByPlaceholderText('app.newApp.appDescriptionPlaceholder')).toHaveValue('')
  await user.clear(screen.getByPlaceholderText('app.newApp.appNamePlaceholder'))
  await user.type(screen.getByPlaceholderText('app.newApp.appNamePlaceholder'), 'My app')
  await user.click(screen.getByRole('button', { name: /common\.operation\.create/ }))
  await waitFor(() => expect(testNavigation.router.push).toHaveBeenCalledWith('/created-app'))
  expect(
    request.mock.calls
      .map(([url]) => new URL(url).pathname.replace('/console/api', ''))
      .filter((path) => path !== '/features'),
  ).toEqual(['/explore/apps/catalog-Alpha', '/apps/imports'])
  expect(await request.mock.calls[1]![2].request.json()).toMatchObject({
    yaml_content: 'fresh-dsl',
    name: 'My app',
    description: '',
  })
  expect(trackCreateApp).toHaveBeenCalledWith({
    source: 'studio_template_list',
    templateId: 'catalog-Alpha',
    appMode: 'chat',
  })
  expect(checkDependencies).toHaveBeenCalledWith('created-app')
  expect(getRedirectionPath).toHaveBeenCalledWith(
    expect.objectContaining({ id: 'created-app', permission_keys: ['app.edit'] }),
    expect.any(Object),
  )
})

it('reports an Agent template created without a bound agent so the roster can close its picker', async () => {
  request.mockImplementation(async (url: string) => {
    const path = decodeURIComponent(new URL(url).pathname.replace('/console/api', ''))
    if (path === '/explore/apps/catalog-Assistant Agent')
      return Response.json({
        ...detail,
        id: 'catalog-Assistant Agent',
        mode: 'agent',
        version_id: 'version-1',
      })
    if (path === '/apps/imports') return Response.json({ ...imported, app_mode: 'agent' })
    // The created app has no bound agent yet, so the redirect falls back to the roster.
    if (path === '/apps/created-app') return Response.json({ id: 'created-app', mode: 'agent' })
    throw new Error(`Unexpected request: ${url}`)
  })
  agentPermissions.canImport = true
  const onCreated = vi.fn()
  const user = userEvent.setup()
  renderApps(
    { recommended_apps: [createEntry('Assistant Agent', 0, 'agent')], categories: ['Assistant'] },
    ['app.create_and_management'],
    'agent',
    onCreated,
  )
  await openFirst(user)
  await user.click(screen.getByRole('button', { name: /common\.operation\.create/ }))

  await waitFor(() => expect(testNavigation.router.push).toHaveBeenCalledWith('/created-app'))
  expect(getRedirectionPath).toHaveBeenCalledWith(
    expect.not.objectContaining({ bound_agent_id: expect.anything() }),
    expect.any(Object),
  )
  expect(onCreated).toHaveBeenCalledTimes(1)
})

it('keeps the submitted modal and draft while reporting detail failure without import or navigation', async () => {
  const user = userEvent.setup()
  let rejectDetail: ((reason: Error) => void) | undefined
  request.mockImplementation(
    () =>
      new Promise<Response>((_resolve, reject) => {
        rejectDetail = reject
      }),
  )
  renderApps()
  await openFirst(user)
  await user.click(screen.getByRole('button', { name: /common\.operation\.create/ }))
  await waitFor(() => expect(request).toHaveBeenCalledOnce())
  expect(screen.getByRole('dialog')).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: 'app.newApp.name' })).toHaveAttribute('readonly')
  await act(async () => rejectDetail?.(new Error('Unavailable')))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Unavailable'))
  expect(request).toHaveBeenCalledOnce()
  expect(trackCreateApp).not.toHaveBeenCalled()
  expect(testNavigation.router.push).not.toHaveBeenCalled()
})

it('does not import an Agent detail through the Studio App template picker', async () => {
  const user = userEvent.setup()
  request.mockImplementation(async (url: string) => {
    if (new URL(url).pathname.endsWith('/explore/apps/catalog-Alpha'))
      return Response.json({ ...detail, mode: 'agent', version_id: 'v1', export_data: '' })
    throw new Error(`Unexpected request: ${url}`)
  })
  renderApps()

  await openFirst(user)
  await user.click(screen.getByRole('button', { name: /common\.operation\.create/ }))

  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('app.newApp.appCreateFailed'))
  expect(request).toHaveBeenCalledOnce()
  expect(trackCreateApp).not.toHaveBeenCalled()
})

it('supports nullable metadata without inventing a name and requires a name before importing', async () => {
  const user = userEvent.setup()
  renderApps({
    recommended_apps: [{ app_id: 'null-app', app: null, can_trial: false }],
    categories: [],
  })
  await openFirst(user)
  expect(screen.getByPlaceholderText('app.newApp.appNamePlaceholder')).toHaveValue('')
  await user.click(screen.getByRole('button', { name: /common\.operation\.create/ }))
  expect(request).not.toHaveBeenCalled()
  expect(screen.getByRole('dialog')).toBeInTheDocument()
})

it('does not expose creation actions without app management permission', () => {
  renderApps(catalog, [])
  expect(screen.getByTitle('Alpha')).toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: /^app\.newApp\.useTemplate/ }),
  ).not.toBeInTheDocument()
})
