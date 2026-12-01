import type { MyPermissionsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { consoleQueryKey } from '@/test/console/operation-hooks'

const currentWorkspacePermissionsQueryKey = consoleQueryKey(
  'workspaces.current.rbac.myPermissions.get',
)

export const createWorkspacePermissionsFixture = (
  permissionKeys: readonly string[] = [],
): MyPermissionsResponse => ({
  workspace: {
    permission_keys: [...permissionKeys],
  },
  app: {
    default_permission_keys: [],
    overrides: [],
  },
  dataset: {
    default_permission_keys: [],
    overrides: [],
  },
})

export const seedWorkspacePermissionsQuery = (
  queryClient: QueryClient,
  permissionKeys: readonly string[] = [],
) => {
  const data = createWorkspacePermissionsFixture(permissionKeys)
  queryClient.setQueryData(currentWorkspacePermissionsQueryKey, data)
  return data
}

export const ensureWorkspacePermissionsQuery = (
  queryClient: QueryClient,
  permissionKeys: readonly string[] = [],
) => {
  // oxlint-disable-next-line dify/no-query-data-type-parameters -- consoleQueryKey builds an untagged key so partial console mocks cannot supply a DataTag
  const existingPermissions = queryClient.getQueryData<MyPermissionsResponse>(
    currentWorkspacePermissionsQueryKey,
  )
  if (existingPermissions === undefined)
    return seedWorkspacePermissionsQuery(queryClient, permissionKeys)

  return existingPermissions
}
