import { createStore } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { permissionContextAtom, permissionContextLoadingAtom } from '../permission-state'

function setup({ accountProfile }: { accountProfile: { id: string; name?: string } | null }) {
  const queryClient = createConsoleQueryClient()
  createConsoleQueryWrapper({
    queryClient,
    accountProfile,
    workspacePermissionKeys: ['app.create_and_management'],
    systemFeatures: { rbac_enabled: true, deployment_edition: 'ENTERPRISE' },
  })
  const store = createStore()
  store.set(queryClientAtom, queryClient)
  onTestFinished(store.sub(permissionContextAtom, () => {}))
  onTestFinished(store.sub(permissionContextLoadingAtom, () => {}))
  return { queryClient, store }
}

it('is loading until the account profile arrives', async () => {
  vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise(() => {}))
  const { queryClient, store } = setup({ accountProfile: null })
  expect(store.get(permissionContextLoadingAtom)).toBe(true)

  seedAccountProfileQuery(queryClient, { id: 'user-1' })

  await vi.waitFor(() => expect(store.get(permissionContextLoadingAtom)).toBe(false))
  expect(store.get(permissionContextAtom)).toEqual({
    currentUserId: 'user-1',
    workspacePermissionKeys: ['app.create_and_management'],
    appDeployEnabled: false,
    resourceAccessConfigAvailable: true,
  })
})

it('keeps the same context when the profile changes but the user does not', async () => {
  const { queryClient, store } = setup({ accountProfile: { id: 'user-1', name: 'Before' } })
  const context = store.get(permissionContextAtom)

  seedAccountProfileQuery(queryClient, { id: 'user-1', name: 'After' })
  await new Promise((resolve) => setTimeout(resolve))
  expect(store.get(permissionContextAtom)).toBe(context)

  seedAccountProfileQuery(queryClient, { id: 'user-2' })
  await vi.waitFor(() => expect(store.get(permissionContextAtom).currentUserId).toBe('user-2'))
})
