import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { GetWorkspacesCurrentSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { createStore } from 'jotai'
import type { UserProfileWithMeta } from '@/features/account-profile/client'
import type { PermissionContext } from '@/utils/permission'
import { atom } from 'jotai'
import { atomWithQuery } from 'jotai-tanstack-query'
import { TEST_WORKSPACE_ID } from './ids'
import { consoleQueryKey } from './operation-hooks'
import { createSystemFeaturesFixture } from './system-features'

export type ConsoleStateFixture = {
  userProfile?: {
    id?: string
    name?: string
    email?: string
    avatar?: string | null
    avatar_url?: string | null
    is_password_set?: boolean
  } | null
  currentWorkspace?: Partial<GetWorkspacesCurrentSummaryResponse> | null
  isCurrentWorkspaceManager?: boolean
  isCurrentWorkspaceOwner?: boolean
  isCurrentWorkspaceDatasetOperator?: boolean
  isLoadingCurrentWorkspace?: boolean
  isLoadingWorkspacePermissionKeys?: boolean
  workspacePermissionKeys?: string[]
  datasetRbacEnabled?: boolean
  deploymentEdition?: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD'
  brandingEnabled?: boolean
  refreshCurrentWorkspace?: () => void
}

type ConsoleStateFixtureResolver = () => ConsoleStateFixture
type JotaiStore = ReturnType<typeof createStore>
type ConsoleStateOwner = 'workspace' | 'permission' | 'systemFeatures'

const defaultCurrentWorkspace = {
  id: TEST_WORKSPACE_ID,
  name: 'Workspace',
  plan: null,
  credits: null,
  role: 'owner',
  max_active_requests: 0,
} satisfies GetWorkspacesCurrentSummaryResponse

const currentWorkspaceAtom = atom<GetWorkspacesCurrentSummaryResponse>(defaultCurrentWorkspace)
const currentWorkspaceIdAtom = atom((get) => get(currentWorkspaceAtom).id)
const isCurrentWorkspaceManagerAtom = atom(false)
const isCurrentWorkspaceOwnerAtom = atom(false)
const isCurrentWorkspaceDatasetOperatorAtom = atom(false)
const currentWorkspaceLoadingAtom = atom(false)
const currentWorkspaceLoadErrorAtom = atom<unknown>(null)
const refreshCurrentWorkspaceCallbackAtom = atom({ callback: () => {} })
const refreshCurrentWorkspaceAtom = atom(null, (get) =>
  get(refreshCurrentWorkspaceCallbackAtom).callback(),
)

const workspacePermissionKeysAtom = atom<string[]>([])
const workspacePermissionKeysLoadingAtom = atom(false)
const workspacePermissionKeysLoadErrorAtom = atom<unknown>(null)
const mockedUserProfileIdAtom = atom<string | null | undefined>(undefined)

const systemFeaturesAtom = atom(createSystemFeaturesFixture())
const deploymentEditionAtom = atom((get) => get(systemFeaturesAtom).deployment_edition)
const brandingEnabledAtom = atom((get) => get(systemFeaturesAtom).branding.enabled)

// Keep runtime console imports out of state-fixture because query-provider loads it before
// suites that mock `@/service/console` with top-level helper imports.
const accountProfileQueryKey = consoleQueryKey('account.profile.get')
const systemFeaturesQueryKey = consoleQueryKey('systemFeatures.get')

const userProfileQueryAtom = atomWithQuery<UserProfileWithMeta>(() => ({
  queryKey: accountProfileQueryKey,
  queryFn: () => new Promise<UserProfileWithMeta>(() => {}),
  enabled: false,
}))
const systemFeaturesQueryAtom = atomWithQuery<GetSystemFeaturesResponse>(() => ({
  queryKey: systemFeaturesQueryKey,
  queryFn: () => new Promise<GetSystemFeaturesResponse>(() => {}),
  enabled: false,
}))
const resolvedFeaturesAtom = atom(
  (get) => get(systemFeaturesQueryAtom).data ?? get(systemFeaturesAtom),
)
const appDeployEnabledAtom = atom((get) => get(resolvedFeaturesAtom).enable_app_deploy === true)
const resourceAccessConfigAvailableAtom = atom((get) => {
  const features = get(resolvedFeaturesAtom)
  return Boolean(features.rbac_enabled) && features.deployment_edition !== 'CLOUD'
})
const permissionContextAtom = atom<PermissionContext>((get) => ({
  currentUserId: get(mockedUserProfileIdAtom) ?? get(userProfileQueryAtom).data?.profile.id ?? null,
  workspacePermissionKeys: get(workspacePermissionKeysAtom),
  appDeployEnabled: get(appDeployEnabledAtom),
  resourceAccessConfigAvailable: get(resourceAccessConfigAvailableAtom),
}))

const consoleStateFixtureResolvers: Partial<
  Record<ConsoleStateOwner, ConsoleStateFixtureResolver>
> = {}

const registerConsoleStateFixture = (
  owner: ConsoleStateOwner,
  getState: ConsoleStateFixtureResolver,
) => {
  consoleStateFixtureResolvers[owner] = getState
}

export const seedRegisteredConsoleStateFixture = (store: JotaiStore) => {
  const resolvers = Object.values(consoleStateFixtureResolvers)
  if (!resolvers.length) return false

  const state = Object.assign({}, ...resolvers.map((resolve) => resolve()))
  store.set(currentWorkspaceAtom, {
    ...defaultCurrentWorkspace,
    ...state.currentWorkspace,
  })
  store.set(isCurrentWorkspaceManagerAtom, state.isCurrentWorkspaceManager ?? false)
  store.set(isCurrentWorkspaceOwnerAtom, state.isCurrentWorkspaceOwner ?? false)
  store.set(isCurrentWorkspaceDatasetOperatorAtom, state.isCurrentWorkspaceDatasetOperator ?? false)
  store.set(currentWorkspaceLoadingAtom, state.isLoadingCurrentWorkspace ?? false)
  store.set(workspacePermissionKeysAtom, state.workspacePermissionKeys ?? [])
  store.set(workspacePermissionKeysLoadingAtom, state.isLoadingWorkspacePermissionKeys ?? false)
  store.set(mockedUserProfileIdAtom, state.userProfile?.id)
  store.set(
    systemFeaturesAtom,
    createSystemFeaturesFixture({
      rbac_enabled: state.datasetRbacEnabled ?? false,
      deployment_edition: state.deploymentEdition ?? 'COMMUNITY',
      branding: {
        enabled: state.brandingEnabled ?? false,
      },
    }),
  )
  store.set(refreshCurrentWorkspaceCallbackAtom, {
    callback: state.refreshCurrentWorkspace ?? (() => {}),
  })

  return true
}

export const createWorkspaceStateModuleMock = (getState: ConsoleStateFixtureResolver) => {
  registerConsoleStateFixture('workspace', () => {
    const state = getState()
    return {
      currentWorkspace: state.currentWorkspace,
      isCurrentWorkspaceManager: state.isCurrentWorkspaceManager,
      isCurrentWorkspaceOwner: state.isCurrentWorkspaceOwner,
      isCurrentWorkspaceDatasetOperator: state.isCurrentWorkspaceDatasetOperator,
      isLoadingCurrentWorkspace: state.isLoadingCurrentWorkspace,
      refreshCurrentWorkspace: state.refreshCurrentWorkspace,
    }
  })
  return {
    currentWorkspaceAtom,
    currentWorkspaceIdAtom,
    isCurrentWorkspaceManagerAtom,
    isCurrentWorkspaceOwnerAtom,
    isCurrentWorkspaceDatasetOperatorAtom,
    currentWorkspaceLoadingAtom,
    currentWorkspaceLoadErrorAtom,
    refreshCurrentWorkspaceAtom,
  }
}

export const createPermissionStateModuleMock = (getState: ConsoleStateFixtureResolver) => {
  registerConsoleStateFixture('permission', () => {
    const state = getState()
    return {
      userProfile: state.userProfile,
      workspacePermissionKeys: state.workspacePermissionKeys,
      isLoadingWorkspacePermissionKeys: state.isLoadingWorkspacePermissionKeys,
    }
  })
  return {
    workspacePermissionKeysAtom,
    workspacePermissionKeysLoadingAtom,
    workspacePermissionKeysLoadErrorAtom,
    permissionContextAtom,
    permissionContextLoadingAtom: workspacePermissionKeysLoadingAtom,
  }
}

export const createSystemFeaturesStateModuleMock = (getState: ConsoleStateFixtureResolver) => {
  registerConsoleStateFixture('systemFeatures', () => ({
    deploymentEdition: getState().deploymentEdition,
    brandingEnabled: getState().brandingEnabled,
  }))
  return {
    deploymentEditionAtom,
    brandingEnabledAtom,
    appDeployEnabledAtom,
    resourceAccessConfigAvailableAtom,
  }
}
