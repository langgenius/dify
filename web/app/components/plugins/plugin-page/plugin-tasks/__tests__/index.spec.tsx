import type { PluginStatus, PluginTask } from '@/app/components/plugins/types'
import { zGetWorkspacesCurrentPluginMarketplacePkgResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { QueryObserver } from '@tanstack/react-query'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { PermissionType, PluginSource, TaskStatus } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { rememberStartedTaskIcon } from '@/service/console/plugin-task-cache'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createPluginEntity } from '@/test/fixtures/plugin'
import PluginTasks from '../index'

const requests = vi.hoisted(() => ({
  list: vi.fn(),
  clear: vi.fn(),
  refresh: vi.fn(),
  preview: vi.fn(),
  installed: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.tasks.get': requests.list,
      'workspaces.current.plugin.marketplace.pkg.get': requests.preview,
      'workspaces.current.plugin.list.installations.ids.post': requests.installed,
      'workspaces.current.plugin.tasks.byTaskId.delete.byIdentifier.post': requests.clear,
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: PermissionType.everyone,
        debug_permission: PermissionType.everyone,
      }),
    }),
  }
})
// Refreshing unrelated catalogs has its own service tests.
vi.mock('@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list', () => ({
  default: () => ({ refreshPluginList: requests.refresh }),
}))

const plugin = (name: string, status: TaskStatus, message = ''): PluginStatus => ({
  plugin_unique_identifier: `test/${name}:1.0.0`,
  plugin_id: `test/${name}`,
  source: PluginSource.marketplace,
  status,
  message,
  icon: 'test-icon.png',
  labels: { en_US: name },
  taskId: 'task-1',
})
let tasks: PluginTask[]
const task = (plugins: PluginStatus[], id = 'task-1'): PluginTask => ({
  id,
  plugins,
  created_at: '',
  updated_at: '',
  status: plugins.some((p) => p.status === TaskStatus.running || p.status === TaskStatus.pending)
    ? TaskStatus.running
    : plugins.some((p) => p.status === TaskStatus.failed)
      ? TaskStatus.failed
      : TaskStatus.success,
  total_plugins: plugins.length,
  completed_plugins: plugins.filter((p) => p.status === TaskStatus.success).length,
})
const render = () =>
  renderWithConsoleQuery(<PluginTasks />, { workspacePermissionKeys: ['plugin.install'] })

beforeEach(() => {
  vi.clearAllMocks()
  tasks = []
  requests.list.mockImplementation(async () => ({ tasks }))
  requests.clear.mockImplementation(
    async ({ params }: { params: { task_id: string; identifier: string } }) => {
      tasks = tasks
        .map((t) =>
          t.id === params.task_id
            ? task(
                t.plugins.filter((p) => p.plugin_unique_identifier !== params.identifier),
                t.id,
              )
            : t,
        )
        .filter((t) => t.plugins.length > 0)
      return {}
    },
  )
})

describe('plugin installation tasks', () => {
  it('lets the last install dialog cancel both requests while its failed task stays open', async () => {
    const user = userEvent.setup()
    const failed = plugin('retry', TaskStatus.failed)
    tasks = [task([failed])]
    const { queryClient } = render()
    await user.click(await screen.findByRole('button', { name: /plugin.task.installedError/ }))
    const api = consoleQuery.workspaces.current.plugin
    const keys = [
      api.marketplace.pkg.get.queryKey({
        input: { query: { plugin_unique_identifier: failed.plugin_unique_identifier } },
      }),
      api.list.installations.ids.post.queryKey({
        input: { body: { plugin_ids: [failed.plugin_id] } },
      }),
    ]
    for (const queryKey of keys) {
      const pending = createDeferred<never>()
      const started = createDeferred<AbortSignal>()
      const observer = new QueryObserver(queryClient, {
        queryKey,
        queryFn: ({ signal }) => {
          started.resolve(signal)
          return pending.promise
        },
      })
      const close = observer.subscribe(() => {})
      const signal = await started.promise
      close()
      expect(signal.aborted).toBe(true)
      pending.reject(new Error('closed'))
    }
    expect(screen.getByTestId('plugin-task-list')).toBeVisible()
  })

  it('uses cached declarations for matching tasks and leaves other versions unclassified without fetching metadata', async () => {
    const user = userEvent.setup()
    const preview = { ...plugin('preview', TaskStatus.running), icon: 'broken.svg' }
    const installed = { ...plugin('installed', TaskStatus.running), icon: '' }
    const stale = { ...plugin('stale', TaskStatus.running), icon: '' }
    tasks = [task([preview, installed, stale])]
    const { queryClient } = render()
    const entity = createPluginEntity()
    queryClient.setQueryData(
      consoleQuery.workspaces.current.plugin.marketplace.pkg.get.queryKey({
        input: { query: { plugin_unique_identifier: preview.plugin_unique_identifier } },
      }),
      zGetWorkspacesCurrentPluginMarketplacePkgResponse.parse({
        manifest: { ...entity.declaration, category: 'model', icon: '' },
      }),
    )
    for (const [status, version] of [
      [installed, installed.plugin_unique_identifier],
      [stale, 'test/stale:0.9.0'],
    ] as const) {
      queryClient.setQueryData(
        consoleQuery.workspaces.current.plugin.list.installations.ids.post.queryKey({
          input: { body: { plugin_ids: [status.plugin_id] } },
        }),
        {
          plugins: [
            {
              ...entity,
              plugin_id: status.plugin_id,
              plugin_unique_identifier: version,
              declaration: { ...entity.declaration, category: 'datasource', icon: '' },
            },
          ],
        },
      )
    }
    await user.click(await screen.findByRole('button', { name: 'plugin.task.installing' }))
    const list = screen.getByTestId('plugin-task-list')
    expect(list.querySelector('[data-category="datasource"]')).toBeVisible()
    expect(list.querySelector('.i-ri-puzzle-2-line')).toBeVisible()
    fireEvent.error(screen.getByAltText(''))
    expect(list.querySelector('[data-category="model"]')).toBeVisible()
    expect(requests.preview).not.toHaveBeenCalled()
    expect(requests.installed).not.toHaveBeenCalled()
  })

  it('uses exact package identity from started tasks and loaded installed catalog pages', async () => {
    const user = userEvent.setup()
    const [local, legacy, filtered, stale] = ['local', 'legacy', 'filtered', 'stale'].map(
      (name) => ({ ...plugin(name, TaskStatus.running), icon: '' }),
    )
    tasks = [task([local!, legacy!, filtered!, stale!])]
    const { queryClient } = render()
    rememberStartedTaskIcon(queryClient, 'task-1', local!.plugin_unique_identifier, {
      category: 'trigger',
      icon: '',
      icon_dark: null,
    })
    const entry = (status: PluginStatus, category: 'extension' | 'datasource' | 'tool') => {
      const entity = createPluginEntity({
        plugin_id: status.plugin_id,
        plugin_unique_identifier: status.plugin_unique_identifier,
      })
      return { ...entity, declaration: { ...entity.declaration, category, icon: '' } }
    }
    const api = consoleQuery.workspaces.current.plugin
    const old = entry(stale!, 'tool')
    queryClient.setQueryData(
      api.list.get.key({ type: 'infinite', input: { query: { page_size: 100 } } }),
      {
        pages: [
          {
            plugins: [
              entry(legacy!, 'extension'),
              { ...old, plugin_unique_identifier: 'test/stale:0.8.0' },
            ],
          },
        ],
        pageParams: [1],
      },
    )
    queryClient.setQueryData(
      api.byCategory.list.get.key({
        type: 'infinite',
        input: { params: { category: 'datasource' } },
      }),
      { pages: [{ plugins: [entry(filtered!, 'datasource')] }], pageParams: [1] },
    )
    await user.click(await screen.findByRole('button', { name: 'plugin.task.installing' }))
    const list = screen.getByTestId('plugin-task-list')
    for (const category of ['trigger', 'datasource', 'extension'])
      expect(list.querySelector(`[data-category="${category}"]`)).toBeVisible()
    expect(list.querySelector('[data-category="tool"]')).toBeNull()
    expect(list.querySelectorAll('.i-ri-puzzle-2-line')).toHaveLength(1)
    expect(requests.preview).not.toHaveBeenCalled()
    expect(requests.installed).not.toHaveBeenCalled()
  })

  it('hides the task trigger after an empty server response', async () => {
    const { queryClient } = render()
    await waitFor(() => expect(queryClient.isFetching()).toBe(0))
    expect(requests.list).toHaveBeenCalledOnce()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it.each([
    { statuses: [TaskStatus.pending, TaskStatus.running], tip: 'installing', badge: null },
    {
      statuses: [TaskStatus.running, TaskStatus.success],
      tip: 'installingWithSuccess',
      badge: null,
    },
    {
      statuses: [TaskStatus.running, TaskStatus.failed],
      tip: 'installingWithError',
      badge: 'error',
    },
    { statuses: [TaskStatus.success], tip: 'installSuccess', badge: 'success' },
    { statuses: [TaskStatus.success, TaskStatus.failed], tip: 'installedError', badge: 'error' },
  ])('announces $tip and opens the actual task list', async ({ statuses, tip, badge }) => {
    const user = userEvent.setup()
    tasks = [task(statuses.map((status, index) => plugin(`Plugin ${index}`, status)))]
    render()
    const trigger = await screen.findByRole('button', {
      name: new RegExp(`^plugin\\.task\\.${tip}(?::|$)`),
    })
    const allBadges = ['success', 'error'] as const
    const expectedBadges = badge ? [badge] : []
    for (const kind of expectedBadges)
      expect(screen.getByTestId(`task-status-${kind}-badge`)).toBeInTheDocument()
    for (const kind of allBadges.filter((candidate) => !expectedBadges.includes(candidate)))
      expect(screen.queryByTestId(`task-status-${kind}-badge`)).not.toBeInTheDocument()
    await user.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    for (const [index] of statuses.entries())
      expect(await screen.findByText(`Plugin ${index}`)).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(trigger).toHaveAttribute('aria-expanded', 'false'))
  })

  it.each([
    { status: TaskStatus.success, tip: 'installSuccess', message: 'plugin.task.installed' },
    { status: TaskStatus.failed, tip: 'installedError', message: 'Network error' },
  ])(
    'updates an open task list when installation ends with $status',
    async ({ status, tip, message }) => {
      const user = userEvent.setup()
      tasks = [task([plugin('Search plugin', TaskStatus.running, 'Downloading package')])]
      const { queryClient } = render()
      await user.click(await screen.findByRole('button', { name: 'plugin.task.installing' }))
      expect(await screen.findByText('Downloading package')).toBeInTheDocument()
      tasks = [task([plugin('Search plugin', status, status === TaskStatus.failed ? message : '')])]
      await act(async () => {
        await queryClient.invalidateQueries({
          queryKey: consoleQuery.workspaces.current.plugin.tasks.get.key(),
        })
      })
      expect(
        await screen.findByRole('button', { name: new RegExp(`^plugin\\.task\\.${tip}(?::|$)`) }),
      ).toHaveAttribute('aria-expanded', 'true')
      expect(screen.getByText(message)).toBeInTheDocument()
      expect(screen.queryByText('Downloading package')).not.toBeInTheDocument()
    },
  )

  it('clears only failed plugins across tasks and keeps running and successful entries visible', async () => {
    const user = userEvent.setup()
    tasks = [
      task([
        plugin('Running', TaskStatus.running),
        plugin('Installed', TaskStatus.success),
        plugin('Failed A', TaskStatus.failed, 'Error A'),
      ]),
      task(
        [plugin('Pending', TaskStatus.pending), plugin('Failed B', TaskStatus.failed, 'Error B')],
        'task-2',
      ),
    ]
    render()
    await user.click(
      await screen.findByRole('button', { name: /^plugin\.task\.installingWithError(?::|$)/ }),
    )
    expect(
      screen.getByRole('heading', { name: 'plugin.task.runningPlugins (2)' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'plugin.task.successPlugins (1)' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'plugin.task.errorPlugins (2)' }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'plugin.task.errorPlugins plugin.task.clearAll' }),
    )
    await waitFor(() => expect(requests.clear).toHaveBeenCalledTimes(2))
    expect(requests.clear).toHaveBeenCalledWith({
      params: { task_id: 'task-1', identifier: 'test/Failed A:1.0.0' },
    })
    expect(requests.clear).toHaveBeenCalledWith({
      params: { task_id: 'task-2', identifier: 'test/Failed B:1.0.0' },
    })
    await waitFor(() => expect(screen.queryByText('Failed B')).not.toBeInTheDocument())
    expect(screen.queryByText('Failed A')).not.toBeInTheDocument()
    for (const name of ['Running', 'Pending', 'Installed'])
      expect(screen.getByText(name)).toBeInTheDocument()
  })

  it('clears completed successes and failures together and hides the empty menu', async () => {
    const user = userEvent.setup()
    tasks = [task([plugin('Installed', TaskStatus.success), plugin('Failed', TaskStatus.failed)])]
    render()
    await user.click(
      await screen.findByRole('button', { name: /^plugin\.task\.installedError(?::|$)/ }),
    )
    await user.click(
      screen.getByRole('button', { name: 'plugin.task.successPlugins plugin.task.clearAll' }),
    )
    await waitFor(() => expect(screen.queryByText('Installed')).not.toBeInTheDocument())
    expect(requests.clear.mock.calls).toEqual([
      [{ params: { task_id: 'task-1', identifier: 'test/Installed:1.0.0' } }],
      [{ params: { task_id: 'task-1', identifier: 'test/Failed:1.0.0' } }],
    ])
    expect(
      screen.queryByRole('button', { name: /^plugin\.task\.installedError(?::|$)/ }),
    ).not.toBeInTheDocument()
  })

  it('waits for an individual clear request before refreshing and closing the last failure', async () => {
    const user = userEvent.setup()
    const pending = createDeferred<object>()
    requests.clear.mockReturnValueOnce(pending.promise)
    tasks = [task([plugin('Failed', TaskStatus.failed)])]
    render()
    await user.click(
      await screen.findByRole('button', { name: /^plugin\.task\.installedError(?::|$)/ }),
    )
    await user.click(screen.getByRole('button', { name: 'Clear Failed' }))
    expect(requests.clear).toHaveBeenCalledExactlyOnceWith({
      params: { task_id: 'task-1', identifier: 'test/Failed:1.0.0' },
    })
    expect(requests.list).toHaveBeenCalledOnce()
    expect(screen.getByText('Failed')).toBeInTheDocument()
    tasks = []
    pending.resolve({})
    await waitFor(() => expect(requests.list).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.queryByText('Failed')).not.toBeInTheDocument())
  })
})
