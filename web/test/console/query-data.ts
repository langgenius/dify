import type {
  EducationStatusResponse,
  GetAccountProfileResponse,
} from '@dify/contracts/api/console/account/types.gen'
import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { GetFeaturesResponse } from '@dify/contracts/api/console/features/types.gen'
import type { KnowledgeFsFeaturesResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type {
  GetSystemFeaturesLicenseResponse,
  GetSystemFeaturesResponse,
} from '@dify/contracts/api/console/system-features/types.gen'
import type { GetWorkspacesCurrentSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type {
  RenderHookOptions,
  RenderHookResult,
  RenderOptions,
  RenderResult,
} from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import type { DeepPartial } from './system-features'
import type { Permissions } from '@/app/components/plugins/types'
import type { UserProfileWithMeta } from '@/features/account-profile/client'
import { noop } from '@tanstack/react-query'
import { render, renderHook } from '@testing-library/react'
import { createElement, Fragment } from 'react'
import { consoleQuery } from '@/service/console'
import { createTestQueryClient } from '@/test/query-client'
import { ensureAccountProfileQuery, seedAccountProfileQuery } from './account-profile'
import {
  currentWorkspaceQueryKey,
  ensureCurrentWorkspaceQuery,
  seedCurrentWorkspaceQuery,
} from './current-workspace'
import { createFeaturesFixture } from './features-fixture'
import { consoleQueryKey } from './operation-hooks'
import { createQueryClientWrapper } from './query-client'
import { createSystemFeaturesFixture, createSystemFeaturesLicenseFixture } from './system-features'
import {
  ensureWorkspacePermissionsQuery,
  seedWorkspacePermissionsQuery,
} from './workspace-permissions'

type QueryKeyProvider = {
  queryKey: () => readonly unknown[]
}

type TrialModelsQueryProvider = {
  get?: QueryKeyProvider
}

type AppDslVersionQueryProvider = {
  get?: QueryKeyProvider
}

type CurrentWorkspaceQueryProvider = {
  summary?: {
    get?: QueryKeyProvider
  }
}

const fallbackTrialModelsQueryKey = consoleQueryKey('trialModels.get')
const pluginPolicyQueryKey = consoleQueryKey('workspaces.current.plugin.permission.fetch.get')
const fallbackAppDslVersionQueryKey = consoleQueryKey('appDslVersion.get')

const getTrialModelsQueryKey = () => {
  const trialModelsQuery = (consoleQuery as { trialModels?: TrialModelsQueryProvider }).trialModels

  return trialModelsQuery?.get?.queryKey() ?? fallbackTrialModelsQueryKey
}

const getAppDslVersionQueryKey = () => {
  const appDslVersionQuery = (consoleQuery as { appDslVersion?: AppDslVersionQueryProvider })
    .appDslVersion

  return appDslVersionQuery?.get?.queryKey() ?? fallbackAppDslVersionQueryKey
}

const fallbackKnowledgeFsFeaturesQueryKey = [
  ['console', 'knowledgeFs', 'features', 'get'],
  { type: 'query' },
] as const

// Suites that rebuild `consoleQuery.knowledgeFs` with object spreads drop the generated proxy paths.
const getKnowledgeFsFeaturesQueryKey = () => {
  const knowledgeFsQuery = (
    consoleQuery as { knowledgeFs?: { features?: { get?: QueryKeyProvider } } }
  ).knowledgeFs

  return knowledgeFsQuery?.features?.get?.queryKey() ?? fallbackKnowledgeFsFeaturesQueryKey
}

const getCurrentWorkspaceQueryKey = () => {
  const currentWorkspaceQuery = (
    consoleQuery as {
      workspaces?: { current?: CurrentWorkspaceQueryProvider }
    }
  ).workspaces?.current

  return currentWorkspaceQuery?.summary?.get?.queryKey() ?? currentWorkspaceQueryKey
}

/**
 * Build a QueryClient suitable for tests. Any unseeded query stays in the
 * "pending" state forever because the default queryFn never resolves; this
 * mirrors the behaviour of an in-flight network request without touching the
 * real fetch layer.
 */
export const createConsoleQueryClient = (
  options?: Parameters<typeof createTestQueryClient>[1],
): QueryClient => createTestQueryClient(() => new Promise(() => {}), options)

export const seedSystemFeatures = (
  queryClient: QueryClient,
  overrides: DeepPartial<GetSystemFeaturesResponse> = {},
): GetSystemFeaturesResponse => {
  const data = createSystemFeaturesFixture(overrides)
  const queryKey = consoleQuery.systemFeatures.get.queryKey()
  queryClient.setQueryData(queryKey, data)
  return data
}

export const seedSystemFeaturesLicense = (
  queryClient: QueryClient,
  overrides: DeepPartial<GetSystemFeaturesLicenseResponse> = {},
): GetSystemFeaturesLicenseResponse => {
  const data = createSystemFeaturesLicenseFixture(overrides)
  const queryKey = consoleQuery.systemFeatures.license.get.queryOptions().queryKey
  queryClient.setQueryData(queryKey, data)
  return data
}

export const seedEducationStatus = (
  queryClient: QueryClient,
  overrides: Partial<EducationStatusResponse> = {},
): EducationStatusResponse => {
  const data: EducationStatusResponse = {
    allow_refresh: false,
    can_redeem_discount: false,
    expire_at: null,
    is_student: false,
    result: false,
    ...overrides,
  }
  queryClient.setQueryData(consoleQuery.account.education.get.queryOptions().queryKey, data)
  return data
}

// Matches the default Community system features: plan quotas are unlimited outside Cloud.
const communityFeatures = {
  members: { size: 0, limit: 0 },
  apps: { size: 0, limit: 0 },
  annotation_quota_limit: { size: 0, limit: 0 },
  documents_upload_quota: { size: 0, limit: 0 },
  trigger_event: { usage: 0, limit: -1, reset_date: -1 },
  api_rate_limit: { usage: 0, limit: -1, reset_date: -1 },
  app_runs: { usage: 0, limit: -1, reset_date: -1 },
} satisfies DeepPartial<GetFeaturesResponse>

export const seedFeatures = (
  queryClient: QueryClient,
  overrides: DeepPartial<GetFeaturesResponse> = {},
): GetFeaturesResponse => {
  const data = createFeaturesFixture(overrides)
  queryClient.setQueryData(consoleQuery.features.get.queryKey(), data)
  return data
}

export const seedKnowledgeFsFeatures = (
  queryClient: QueryClient,
  overrides: Partial<KnowledgeFsFeaturesResponse> = {},
): KnowledgeFsFeaturesResponse => {
  const data: KnowledgeFsFeaturesResponse = {
    upload_enabled: false,
    agent_enabled: false,
    ...overrides,
  }
  queryClient.setQueryData(getKnowledgeFsFeaturesQueryKey(), data)
  return data
}

const ensureSystemFeatures = (queryClient: QueryClient) => {
  const queryKey = consoleQuery.systemFeatures.get.queryKey()
  const existingSystemFeatures = queryClient.getQueryData(queryKey)
  if (existingSystemFeatures === undefined) return seedSystemFeatures(queryClient)

  return existingSystemFeatures
}

const seedPendingSystemFeatures = (queryClient: QueryClient) => {
  void queryClient
    .query({
      queryKey: consoleQuery.systemFeatures.get.queryKey(),
      queryFn: () => new Promise<GetSystemFeaturesResponse>(() => {}),
    })
    .catch(noop)
}

const seedTrialModels = (queryClient: QueryClient, trialModels: readonly string[] = []) => {
  queryClient.setQueryData(getTrialModelsQueryKey(), { trial_models: [...trialModels] })
}

const ensureTrialModels = (queryClient: QueryClient) => {
  const queryKey = getTrialModelsQueryKey()
  if (queryClient.getQueryData(queryKey) === undefined) seedTrialModels(queryClient)
}

export const seedAppDslVersion = (queryClient: QueryClient, appDslVersion = '0.6.0') => {
  queryClient.setQueryData(getAppDslVersionQueryKey(), { app_dsl_version: appDslVersion })
}

export const seedAppDetail = (queryClient: QueryClient, appDetail: AppDetailWithSite) => {
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: appDetail.id } } }),
    appDetail,
  )
  return appDetail
}

export type ConsoleQueryTestOptions = {
  /**
   * Partial overrides for the systemFeatures payload. When omitted, the cache
   * is seeded with a valid Community response so consumers using
   * `useSuspenseQuery` resolve immediately. Pass `null` to skip seeding and
   * keep the systemFeatures query in the pending state.
   */
  systemFeatures?: DeepPartial<GetSystemFeaturesResponse> | null
  /**
   * Partial overrides for the signed-in KnowledgeFS capability query. When
   * omitted, every KnowledgeFS capability is seeded as unavailable. Pass `null`
   * to leave the query unseeded. Product availability is
   * `features.enable_knowledge_fs`.
   */
  knowledgeFsFeatures?: Partial<KnowledgeFsFeaturesResponse> | null
  accountProfile?: Partial<GetAccountProfileResponse> | null
  accountProfileMeta?: Partial<UserProfileWithMeta['meta']>
  /**
   * Partial overrides for the workspace features payload. When omitted, the
   * cache is seeded with a Community response, matching the Console layout
   * that hydrates this query. Pass `null` to leave it unseeded.
   */
  features?: DeepPartial<GetFeaturesResponse> | null
  educationStatus?: Partial<EducationStatusResponse>
  currentWorkspace?: Partial<GetWorkspacesCurrentSummaryResponse> | null
  trialModels?: readonly string[] | null
  workspacePermissionKeys?: readonly string[] | null
  /**
   * Seed the workflow clipboard DSL version query only for tests that need it.
   * Omit or pass `null` to leave it unseeded.
   */
  appDslVersion?: string | null
  /**
   * Who the workspace lets install and debug plugins. Everyone when omitted. Pass `null` to leave
   * the query unseeded.
   */
  pluginPolicy?: Permissions | null
  queryClient?: QueryClient
}

type ConsoleQueryWrapper = {
  queryClient: QueryClient
  systemFeatures: GetSystemFeaturesResponse | null
  wrapper: (props: { children: ReactNode }) => ReactElement
}

export const createConsoleQueryWrapper = (
  options: ConsoleQueryTestOptions = {},
): ConsoleQueryWrapper => {
  const queryClient = options.queryClient ?? createConsoleQueryClient()
  if (options.accountProfile !== null) {
    if (options.accountProfile)
      seedAccountProfileQuery(queryClient, options.accountProfile, options.accountProfileMeta)
    else ensureAccountProfileQuery(queryClient, { timezone: 'UTC' }, options.accountProfileMeta)
  }
  const systemFeatures =
    options.systemFeatures === null
      ? null
      : options.systemFeatures
        ? seedSystemFeatures(queryClient, options.systemFeatures)
        : ensureSystemFeatures(queryClient)
  if (options.systemFeatures === null) seedPendingSystemFeatures(queryClient)
  const cloudWorkflowMaxTreeDepth =
    systemFeatures?.deployment_edition === 'CLOUD'
      ? (options.features?.billing?.subscription?.plan ?? 'sandbox') === 'sandbox'
        ? 30
        : 100
      : undefined
  if (options.features) {
    seedFeatures(
      queryClient,
      cloudWorkflowMaxTreeDepth !== undefined
        ? { workflow_max_tree_depth: cloudWorkflowMaxTreeDepth, ...options.features }
        : options.features,
    )
  } else if (
    options.features === undefined &&
    queryClient.getQueryState(consoleQuery.features.get.queryKey()) === undefined
  ) {
    seedFeatures(
      queryClient,
      cloudWorkflowMaxTreeDepth !== undefined
        ? { ...communityFeatures, workflow_max_tree_depth: cloudWorkflowMaxTreeDepth }
        : communityFeatures,
    )
  }
  if (options.knowledgeFsFeatures !== null) {
    const queryKey = getKnowledgeFsFeaturesQueryKey()
    if (options.knowledgeFsFeatures)
      seedKnowledgeFsFeatures(queryClient, options.knowledgeFsFeatures)
    else if (queryClient.getQueryData(queryKey) === undefined) seedKnowledgeFsFeatures(queryClient)
  }
  if (options.educationStatus) seedEducationStatus(queryClient, options.educationStatus)
  if (options.currentWorkspace !== null) {
    const queryKey = getCurrentWorkspaceQueryKey()
    if (options.currentWorkspace)
      seedCurrentWorkspaceQuery(queryClient, options.currentWorkspace, queryKey)
    else ensureCurrentWorkspaceQuery(queryClient, {}, queryKey)
  }
  if (options.workspacePermissionKeys !== null) {
    if (options.workspacePermissionKeys)
      seedWorkspacePermissionsQuery(queryClient, options.workspacePermissionKeys)
    else ensureWorkspacePermissionsQuery(queryClient)
  }
  if (options.pluginPolicy !== null) {
    if (options.pluginPolicy || queryClient.getQueryData(pluginPolicyQueryKey) === undefined)
      queryClient.setQueryData(
        pluginPolicyQueryKey,
        options.pluginPolicy ?? { install_permission: 'everyone', debug_permission: 'everyone' },
      )
  }
  if (options.trialModels !== null) {
    if (options.trialModels) seedTrialModels(queryClient, options.trialModels)
    else ensureTrialModels(queryClient)
  }
  if (options.appDslVersion !== undefined && options.appDslVersion !== null)
    seedAppDslVersion(queryClient, options.appDslVersion)
  const wrapper = createQueryClientWrapper(queryClient)
  return { queryClient, systemFeatures, wrapper }
}

export const renderWithConsoleQuery = (
  ui: ReactElement,
  options: ConsoleQueryTestOptions & Omit<RenderOptions, 'wrapper'> = {},
): RenderResult & {
  queryClient: QueryClient
  systemFeatures: GetSystemFeaturesResponse | null
} => {
  const {
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
    ...renderOptions
  } = options
  const { wrapper, queryClient, systemFeatures } = createConsoleQueryWrapper({
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
  })
  const rendered = render(ui, { wrapper, ...renderOptions })
  return { ...rendered, queryClient, systemFeatures }
}

export const renderHookWithConsoleQuery = <Result, Props = void>(
  callback: (props: Props) => Result,
  /** `wrapper` renders inside the console providers, such as a `NavigationProvider`. */
  options: ConsoleQueryTestOptions & RenderHookOptions<Props> = {},
): RenderHookResult<Result, Props> & {
  queryClient: QueryClient
  systemFeatures: GetSystemFeaturesResponse | null
} => {
  const {
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
    wrapper: InnerWrapper = Fragment,
    ...hookOptions
  } = options
  const {
    wrapper: ConsoleWrapper,
    queryClient,
    systemFeatures,
  } = createConsoleQueryWrapper({
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
  })
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(ConsoleWrapper, null, createElement(InnerWrapper, null, children))
  const rendered = renderHook(callback, { wrapper, ...hookOptions })
  return { ...rendered, queryClient, systemFeatures }
}
