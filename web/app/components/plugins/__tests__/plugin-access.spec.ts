import { act, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient, renderHookWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { usePluginAccess } from '../plugin-access'
import { PermissionType } from '../types'

const requests = vi.hoisted(() => ({
  policy: vi.fn(),
  permissionKeys: vi.fn(),
  workspace: vi.fn(() => new Promise(() => {})),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.permission.fetch.get': requests.policy,
      'workspaces.current.rbac.myPermissions.get': requests.permissionKeys,
      'workspaces.current.summary.get': requests.workspace,
    }),
  }
})

const allKeys = ['plugin.install', 'plugin.delete', 'plugin.debug', 'plugin.plugin_preferences']
const policy = (audience: PermissionType) => ({
  install_permission: audience,
  debug_permission: audience,
})

const renderAccess = ({
  keys = allKeys,
  rbac = false,
  role = 'editor',
}: {
  keys?: string[] | null
  rbac?: boolean
  role?: 'owner' | 'admin' | 'editor' | null
} = {}) => {
  const queryClient = createConsoleQueryClient()
  const view = renderHookWithConsoleQuery(() => usePluginAccess(), {
    queryClient,
    currentWorkspace: role && { role },
    systemFeatures: { rbac_enabled: rbac },
    workspacePermissionKeys: keys,
    pluginPolicy: null,
  })
  return { ...view, queryClient }
}

beforeEach(() => {
  requests.policy.mockReset().mockResolvedValue(policy(PermissionType.everyone))
  requests.permissionKeys.mockReset().mockReturnValue(new Promise(() => {}))
})

describe('without RBAC', () => {
  it.each([
    {
      audience: PermissionType.everyone,
      role: 'editor',
      keys: allKeys,
      install: true,
      debug: true,
    },
    { audience: PermissionType.everyone, role: 'editor', keys: [], install: false, debug: true },
    { audience: PermissionType.admin, role: 'editor', keys: allKeys, install: false, debug: false },
    { audience: PermissionType.admin, role: 'admin', keys: allKeys, install: true, debug: true },
    { audience: PermissionType.admin, role: 'owner', keys: allKeys, install: true, debug: true },
    { audience: PermissionType.noOne, role: 'owner', keys: allKeys, install: false, debug: false },
  ] as const)(
    'policy $audience for $role with keys $keys: install $install, debug $debug',
    async ({ audience, role, keys, install, debug }) => {
      requests.policy.mockResolvedValue(policy(audience))
      const { result } = renderAccess({ keys: [...keys], role })
      expect(result.current).toMatchObject({ isPending: true, canInstall: false, canDebug: false })

      await waitFor(() => expect(result.current.isPending).toBe(false))
      expect(result.current).toMatchObject({
        canInstall: install,
        canDelete: install,
        canDebug: debug,
        canSetPreferences: keys.length > 0,
        canSetPolicy: keys.length > 0,
        isError: false,
      })
    },
  )

  it('keeps install and delete independent', async () => {
    const { result } = renderAccess({ keys: ['plugin.install'] })
    await waitFor(() => expect(result.current.canInstall).toBe(true))
    expect(result.current.canDelete).toBe(false)
  })

  it('does not report a background refresh as a first load', async () => {
    const { result, queryClient } = renderAccess()
    await waitFor(() => expect(result.current.isPending).toBe(false))
    const refresh = createDeferred<ReturnType<typeof policy>>()
    requests.policy.mockReturnValue(refresh.promise)
    const { queryKey } = consoleQuery.workspaces.current.plugin.permission.fetch.get.queryOptions()

    act(() => void queryClient.refetchQueries({ queryKey }))
    await waitFor(() => expect(queryClient.isFetching({ queryKey })).toBe(1))
    expect(result.current).toMatchObject({ canInstall: true, isPending: false })

    await act(async () => refresh.reject(new Error('Unavailable')))
    await waitFor(() => expect(queryClient.getQueryState(queryKey)?.status).toBe('error'))
    expect(result.current).toMatchObject({ canInstall: true, isPending: false, isError: false })
  })

  it('reports a failed policy request as unknown until a retry succeeds', async () => {
    requests.policy.mockRejectedValueOnce(new Error('Unavailable'))
    const { result } = renderAccess()
    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(result.current).toMatchObject({ canInstall: false, isPending: false })

    act(() => result.current.retry())
    await waitFor(() => expect(result.current.canInstall).toBe(true))
    expect(result.current.isError).toBe(false)
  })
})

describe('with RBAC', () => {
  it.each([
    { role: 'editor', keys: allKeys, allowed: true },
    { role: 'admin', keys: [], allowed: false },
  ] as const)(
    'decides by role keys alone: $role with keys $keys gets $allowed',
    ({ role, keys, allowed }) => {
      const { result } = renderAccess({ rbac: true, keys: [...keys], role })
      expect(result.current).toMatchObject({
        canInstall: allowed,
        canDelete: allowed,
        canDebug: allowed,
        canSetPreferences: allowed,
        canSetPolicy: false,
        isPending: false,
      })
      expect(requests.policy).not.toHaveBeenCalled()
    },
  )
})

it.each([
  { missing: 'permission keys', options: { keys: null } },
  { missing: 'workspace', options: { role: null } },
])('stays pending while waiting for the $missing', async ({ options }) => {
  const { result } = renderAccess({ rbac: true, ...options })
  expect(result.current.isPending).toBe(true)
})

it('reports permission keys that failed to load as unknown and loads them again on retry', async () => {
  requests.permissionKeys.mockRejectedValueOnce(new Error('Unavailable'))
  const { result } = renderAccess({ rbac: true, keys: null })
  await waitFor(() => expect(result.current.isError).toBe(true))
  expect(result.current.canInstall).toBe(false)

  requests.permissionKeys.mockResolvedValue({
    workspace: { permission_keys: ['plugin.install'] },
    app: { default_permission_keys: [], overrides: [] },
    dataset: { default_permission_keys: [], overrides: [] },
  })
  act(() => result.current.retry())
  await waitFor(() => expect(result.current.canInstall).toBe(true))
  expect(result.current.isError).toBe(false)
})
