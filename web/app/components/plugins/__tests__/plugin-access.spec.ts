import { act, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderHookWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { usePluginAccess } from '../plugin-access'
import { PermissionType } from '../types'

const requests = vi.hoisted(() => ({
  policy: vi.fn(),
  permissionKeys: vi.fn(),
  workspace: vi.fn(),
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

const allKeys = [
  'plugin.install',
  'plugin.model_config',
  'plugin.delete',
  'plugin.debug',
  'plugin.plugin_preferences',
]
const policy = (audience: PermissionType) => ({
  install_permission: audience,
  debug_permission: audience,
})

const policyKey = consoleQuery.workspaces.current.plugin.permission.fetch.get.queryKey()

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
  requests.workspace.mockReset().mockReturnValue(new Promise(() => {}))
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
      expect(result.current).toMatchObject({
        isInstallPending: true,
        canInstall: false,
        canDebug: false,
      })

      await waitFor(() => expect(result.current.isInstallPending).toBe(false))
      expect(result.current).toMatchObject({
        canInstall: install,
        canUpdate: install,
        canUpdateFromGitHub: install,
        canDelete: install,
        canDebug: debug,
        canSetPreferences: keys.length > 0,
        canSetPolicy: keys.length > 0,
        isInstallError: false,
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
    await waitFor(() => expect(result.current.isInstallPending).toBe(false))
    const refresh = createDeferred<ReturnType<typeof policy>>()
    requests.policy.mockReturnValue(refresh.promise)
    const { queryKey } = consoleQuery.workspaces.current.plugin.permission.fetch.get.queryOptions()

    act(() => void queryClient.refetchQueries({ queryKey }))
    await waitFor(() => expect(queryClient.isFetching({ queryKey })).toBe(1))
    expect(result.current).toMatchObject({ canInstall: true, isInstallPending: false })

    await act(async () => refresh.reject(new Error('Unavailable')))
    await waitFor(() => expect(queryClient.getQueryState(queryKey)?.status).toBe('error'))
    expect(result.current).toMatchObject({
      canInstall: true,
      isInstallPending: false,
      isInstallError: false,
    })
  })

  it('reports a failed policy request as unknown until a retry succeeds', async () => {
    requests.policy.mockRejectedValueOnce(new Error('Unavailable'))
    const { result } = renderAccess()
    await waitFor(() => expect(result.current.isInstallError).toBe(true))
    expect(result.current).toMatchObject({ canInstall: false, isInstallPending: false })

    act(() => result.current.retryInstall())
    await waitFor(() => expect(result.current.canInstall).toBe(true))
    expect(result.current.isInstallError).toBe(false)
  })
})

describe('with RBAC', () => {
  it.each([
    { keys: allKeys, install: true, update: true, github: true, remove: true, debug: true },
    {
      keys: ['plugin.install'],
      install: true,
      update: false,
      github: false,
      remove: false,
      debug: false,
    },
    {
      keys: ['plugin.model_config'],
      install: false,
      update: true,
      github: false,
      remove: false,
      debug: false,
    },
    {
      keys: ['plugin.install', 'plugin.model_config'],
      install: true,
      update: true,
      github: true,
      remove: false,
      debug: false,
    },
    {
      keys: ['plugin.delete'],
      install: false,
      update: false,
      github: false,
      remove: true,
      debug: false,
    },
    {
      keys: ['plugin.debug'],
      install: false,
      update: false,
      github: false,
      remove: false,
      debug: true,
    },
    { keys: [], install: false, update: false, github: false, remove: false, debug: false },
  ])(
    'keys $keys: install $install, update $update, from GitHub $github, delete $remove, debug $debug',
    ({ keys, install, update, github, remove, debug }) => {
      // Neither the role nor the policy matters, so a missing one is not waited for.
      const { result } = renderAccess({ rbac: true, keys, role: null })
      expect(result.current).toMatchObject({
        canInstall: install,
        canUpdate: update,
        canUpdateFromGitHub: github,
        canDelete: remove,
        canDebug: debug,
        canSetPolicy: false,
        isInstallPending: false,
        isInstallError: false,
      })
      expect(requests.policy).not.toHaveBeenCalled()
    },
  )
})

const workspace = { id: 'workspace-1', name: 'Workspace', plan: null, role: 'owner', credits: null }
const permissionKeys = {
  workspace: { permission_keys: ['plugin.install'] },
  app: { default_permission_keys: [], overrides: [] },
  dataset: { default_permission_keys: [], overrides: [] },
}

it('waits for permission keys with RBAC', () => {
  const { result } = renderAccess({ rbac: true, keys: null })
  expect(result.current).toMatchObject({
    isInstallPending: true,
    isInstallError: false,
    canInstall: false,
  })
})

it.each([
  { rbac: true, audience: PermissionType.noOne, keys: ['plugin.install'], replace: false },
  { rbac: true, audience: PermissionType.noOne, keys: ['plugin.delete'], replace: false },
  {
    rbac: true,
    audience: PermissionType.noOne,
    keys: ['plugin.install', 'plugin.delete'],
    replace: true,
  },
  { rbac: false, audience: PermissionType.everyone, keys: ['plugin.install'], replace: true },
  { rbac: false, audience: PermissionType.admin, keys: allKeys, replace: false },
])(
  'replacing with a package, RBAC $rbac, policy $audience, keys $keys: $replace',
  async ({ rbac, audience, keys, replace }) => {
    requests.policy.mockResolvedValue(policy(audience))
    const { result } = renderAccess({ rbac, keys, role: 'editor' })
    await waitFor(() => expect(result.current.isInstallPending).toBe(false))
    expect(result.current.canReplaceWithPackage).toBe(replace)
  },
)

describe('the role', () => {
  // Only the audience of installing decides whether installing needs the role.
  it.each([
    { install: 'admins', debug: 'admins', unknown: true },
    { install: 'admins', debug: 'everyone', unknown: true },
    { install: 'everyone', debug: 'admins', unknown: false },
    { install: 'everyone', debug: 'everyone', unknown: false },
    { install: 'noone', debug: 'admins', unknown: false },
  ] as const)(
    'leaves installing unknown while it is missing, for install $install and debug $debug: $unknown',
    async ({ install, debug, unknown }) => {
      const mixed = { install_permission: install, debug_permission: debug }
      const workspaceRequest = createDeferred<unknown>()
      requests.workspace.mockReturnValue(workspaceRequest.promise)
      requests.policy.mockResolvedValue(mixed)
      const { result, queryClient } = renderAccess({ role: null })
      await waitFor(() => expect(queryClient.getQueryData(policyKey)).toEqual(mixed))
      const known = { canInstall: install === 'everyone', canDebug: debug === 'everyone' }
      await waitFor(() =>
        expect(result.current).toMatchObject({
          ...known,
          isInstallPending: unknown,
          isInstallError: false,
        }),
      )

      await act(async () => workspaceRequest.reject(new Error('Unavailable')))
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))
      await waitFor(() =>
        expect(result.current).toMatchObject({
          ...known,
          isInstallPending: false,
          isInstallError: unknown,
        }),
      )
    },
  )
})

describe('retry', () => {
  const requested = () => ({
    permissionKeys: requests.permissionKeys.mock.calls.length,
    policy: requests.policy.mock.calls.length,
    workspace: requests.workspace.mock.calls.length,
  })

  it.each([
    { failed: 'permissionKeys', expected: { permissionKeys: 2, policy: 1, workspace: 1 } },
    { failed: 'policy', expected: { permissionKeys: 1, policy: 2, workspace: 1 } },
    { failed: 'workspace', expected: { permissionKeys: 1, policy: 1, workspace: 2 } },
  ] as const)('loads only the $failed again when that failed', async ({ failed, expected }) => {
    requests.permissionKeys.mockResolvedValue(permissionKeys)
    requests.policy.mockResolvedValue(policy(PermissionType.admin))
    requests.workspace.mockResolvedValue(workspace)
    requests[failed].mockRejectedValueOnce(new Error('Unavailable'))
    const { result } = renderAccess({ keys: null, role: null })
    await waitFor(() => expect(result.current.isInstallError).toBe(true))
    await waitFor(() => expect(result.current.isInstallPending).toBe(false))
    expect(result.current.canInstall).toBe(false)

    act(() => result.current.retryInstall())
    await waitFor(() => expect(result.current.canInstall).toBe(true))
    expect(result.current.isInstallError).toBe(false)
    expect(requested()).toEqual(expected)
  })
})
