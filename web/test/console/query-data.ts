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
import type { ReactElement, ReactNode } from 'react'
import type { DeepPartial } from './system-features'
import type { Permissions } from '@/app/components/plugins/types'
import type { UserProfileWithMeta } from '@/features/account-profile/client'
import { noop, queryOptions } from '@tanstack/react-query'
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

// Build keys via consoleQueryKey so query-data stays free of @/service/console and its policy graph.
const pendingSystemFeaturesQueryOptions = queryOptions({
  queryKey: consoleQueryKey('systemFeatures.get'),
  queryFn: () => new Promise<GetSystemFeaturesResponse>(() => {}),
})
const systemFeaturesQueryKey = pendingSystemFeaturesQueryOptions.queryKey
const systemFeaturesLicenseQueryKey = consoleQueryKey('systemFeatures.license.get')
const educationStatusQueryKey = consoleQueryKey('account.education.get')
const featuresQueryKey = consoleQueryKey('features.get')
const knowledgeFsFeaturesQueryKey = consoleQueryKey('knowledgeFs.features.get')
const trialModelsQueryKey = consoleQueryKey('trialModels.get')
const pluginPolicyQueryKey = consoleQueryKey('workspaces.current.plugin.permission.fetch.get')
const appDslVersionQueryKey = consoleQueryKey('appDslVersion.get')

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
  queryClient.setQueryData(systemFeaturesQueryKey, data)
  return data
}

export const seedSystemFeaturesLicense = (
  queryClient: QueryClient,
  overrides: DeepPartial<GetSystemFeaturesLicenseResponse> = {},
): GetSystemFeaturesLicenseResponse => {
  const data = createSystemFeaturesLicenseFixture(overrides)
  queryClient.setQueryData(systemFeaturesLicenseQueryKey, data)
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
  queryClient.setQueryData(educationStatusQueryKey, data)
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
  queryClient.setQueryData(featuresQueryKey, data)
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
  queryClient.setQueryData(knowledgeFsFeaturesQueryKey, data)
  return data
}

const ensureSystemFeatures = (queryClient: QueryClient) => {
  const existingSystemFeatures = queryClient.getQueryData(systemFeaturesQueryKey)
  if (existingSystemFeatures === undefined) return seedSystemFeatures(queryClient)

  return existingSystemFeatures
}

const seedPendingSystemFeatures = (queryClient: QueryClient) => {
  void queryClient.query(pendingSystemFeaturesQueryOptions).catch(noop)
}

const seedTrialModels = (queryClient: QueryClient, trialModels: readonly string[] = []) => {
  queryClient.setQueryData(trialModelsQueryKey, { trial_models: [...trialModels] })
}

const ensureTrialModels = (queryClient: QueryClient) => {
  if (queryClient.getQueryData(trialModelsQueryKey) === undefined) seedTrialModels(queryClient)
}

export const seedAppDslVersion = (queryClient: QueryClient, appDslVersion = '0.6.0') => {
  queryClient.setQueryData(appDslVersionQueryKey, { app_dsl_version: appDslVersion })
}

export const seedAppDetail = (queryClient: QueryClient, appDetail: AppDetailWithSite) => {
  queryClient.setQueryData(
    consoleQueryKey('apps.byAppId.get', { params: { app_id: appDetail.id } }),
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
    queryClient.getQueryState(featuresQueryKey) === undefined
  ) {
    seedFeatures(
      queryClient,
      cloudWorkflowMaxTreeDepth !== undefined
        ? { ...communityFeatures, workflow_max_tree_depth: cloudWorkflowMaxTreeDepth }
        : communityFeatures,
    )
  }
  if (options.knowledgeFsFeatures !== null) {
    if (options.knowledgeFsFeatures)
      seedKnowledgeFsFeatures(queryClient, options.knowledgeFsFeatures)
    else if (queryClient.getQueryData(knowledgeFsFeaturesQueryKey) === undefined)
      seedKnowledgeFsFeatures(queryClient)
  }
  if (options.educationStatus) seedEducationStatus(queryClient, options.educationStatus)
  if (options.currentWorkspace !== null) {
    if (options.currentWorkspace)
      seedCurrentWorkspaceQuery(queryClient, options.currentWorkspace, currentWorkspaceQueryKey)
    else ensureCurrentWorkspaceQuery(queryClient, {}, currentWorkspaceQueryKey)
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
