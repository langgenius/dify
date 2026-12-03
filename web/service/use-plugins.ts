import type {
  GetWorkspacesCurrentPluginByCategoryListData,
  PluginCategoryInstalledPluginResponse,
  PluginCategoryListResponse,
  PluginEntity,
  PluginInstallationItemResponse,
  PluginInstallTaskStartResponse,
  PluginListResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { InfiniteData } from '@tanstack/react-query'
import type { AutoUpdateConfig } from '@/app/components/plugins/reference-setting-modal/auto-update-setting/types'
import type {
  Dependency,
  GitHubItemAndMarketPlaceDependency,
  InstallStatusResponse,
  MetaData,
  PackageDependency,
  Permissions,
  Plugin,
  PluginDeclaration,
  PluginDetail,
  PluginTaskIcon,
  ReferenceSetting,
  VersionInfo,
} from '@/app/components/plugins/types'
import type { Collection } from '@/app/components/tools/types'
import {
  zAgentStrategyProviderEntity,
  zDatasourceProviderEntity,
  zEndpointProviderDeclarationResponse,
} from '@dify/contracts/api/console/workspaces/zod.gen'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { cloneDeep } from 'es-toolkit/object'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useRef } from 'react'
import { getMarketplaceReleaseIcons } from '@/app/components/plugins/install-plugin/utils'
import { PluginCategoryEnum, PluginSource, TaskStatus } from '@/app/components/plugins/types'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { consoleQuery } from '@/service/console'
import {
  pluginTaskListInput,
  rememberStartedTaskIcon,
  upsertStartedPluginTask,
} from '@/service/console/plugin-task-cache'
import { pluginTaskListQueryOptions } from '@/service/plugin-install-queries'
import {
  getBoolean,
  getRecord,
  getRecordArray,
  getString,
  getStringArray,
  isRecord,
  normalizeI18nObject,
  normalizeParameterOptions,
  normalizeTriggerCredentialSchema,
  normalizeTriggerEvent,
  normalizeTriggerParameterSchema,
} from '@/service/plugin-normalizers'
import { invalidateInstalledPluginList, refreshPluginList } from '@/service/plugin-refresh'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { hasPermission } from '@/utils/permission'

const TRIGGER_OPTION_CONFIG = { fallbackLabelToValue: true } as const

const normalizePluginCategory = (
  category: PluginInstallationItemResponse['declaration']['category'],
): PluginCategoryEnum => {
  switch (category) {
    case PluginCategoryEnum.tool:
      return PluginCategoryEnum.tool
    case PluginCategoryEnum.model:
      return PluginCategoryEnum.model
    case PluginCategoryEnum.datasource:
      return PluginCategoryEnum.datasource
    case PluginCategoryEnum.trigger:
      return PluginCategoryEnum.trigger
    case PluginCategoryEnum.agent:
      return PluginCategoryEnum.agent
    case PluginCategoryEnum.extension:
      return PluginCategoryEnum.extension
  }
  return PluginCategoryEnum.extension
}

const normalizePluginSource = (source: PluginInstallationItemResponse['source']): PluginSource => {
  switch (source) {
    case PluginSource.github:
      return PluginSource.github
    case PluginSource.marketplace:
      return PluginSource.marketplace
    case PluginSource.local:
      return PluginSource.local
    case PluginSource.debugging:
      return PluginSource.debugging
  }
  return PluginSource.marketplace
}

const normalizePluginMeta = (meta: Record<string, unknown>): MetaData => {
  return {
    repo: getString(meta.repo),
    version: getString(meta.version),
    package: getString(meta.package),
  }
}

const normalizeToolCredential = (
  credential: Record<string, unknown>,
): NonNullable<PluginDeclaration['tool']>['credentials_schema'][number] => ({
  name: getString(credential.name),
  label: normalizeI18nObject(credential.label, getString(credential.name)),
  help: credential.help === null ? null : normalizeI18nObject(credential.help),
  placeholder: normalizeI18nObject(credential.placeholder),
  type: getString(credential.type),
  required: getBoolean(credential.required),
  default: getString(credential.default),
  options: normalizeParameterOptions(credential.options, {
    fallbackLabelToValue: true,
    includeIcon: false,
  }),
})

const normalizePluginToolDeclaration = (value: unknown): PluginDeclaration['tool'] => {
  if (!isRecord(value)) return undefined

  const identity = getRecord(value, 'identity')
  if (!identity) return undefined

  const name = getString(identity.name)

  return {
    identity: {
      author: getString(identity.author),
      name,
      description: normalizeI18nObject(identity.description),
      icon: getString(identity.icon),
      label: normalizeI18nObject(identity.label, name),
      tags: getStringArray(identity.tags),
    },
    credentials_schema: getRecordArray(value, 'credentials_schema').map(normalizeToolCredential),
  }
}

const createEmptyTrigger = (name: string): PluginDeclaration['trigger'] => ({
  events: [],
  identity: {
    author: '',
    name,
    label: normalizeI18nObject(undefined, name),
    description: normalizeI18nObject(undefined),
    icon: '',
    tags: [],
  },
  subscription_constructor: {
    credentials_schema: [],
    oauth_schema: {
      client_schema: [],
      credentials_schema: [],
    },
    parameters: [],
  },
  subscription_schema: [],
})

const normalizePluginTriggerDeclaration = (
  value: unknown,
  fallbackName: string,
): PluginDeclaration['trigger'] => {
  if (!isRecord(value)) return createEmptyTrigger(fallbackName)

  const identity = getRecord(value, 'identity')
  const subscriptionConstructor = getRecord(value, 'subscription_constructor')
  const oauthSchema = getRecord(subscriptionConstructor, 'oauth_schema')

  return {
    events: getRecordArray(value, 'events').map((event) =>
      normalizeTriggerEvent(event, TRIGGER_OPTION_CONFIG),
    ),
    identity: {
      author: getString(identity?.author),
      name: getString(identity?.name) || fallbackName,
      label: normalizeI18nObject(identity?.label, fallbackName),
      description: normalizeI18nObject(identity?.description),
      icon: getString(identity?.icon),
      tags: getStringArray(identity?.tags),
    },
    subscription_constructor: {
      credentials_schema: getRecordArray(subscriptionConstructor, 'credentials_schema').map(
        (schema) => normalizeTriggerCredentialSchema(schema, TRIGGER_OPTION_CONFIG),
      ),
      oauth_schema: {
        client_schema: getRecordArray(oauthSchema, 'client_schema').map((schema) =>
          normalizeTriggerCredentialSchema(schema, TRIGGER_OPTION_CONFIG),
        ),
        credentials_schema: getRecordArray(oauthSchema, 'credentials_schema').map((schema) =>
          normalizeTriggerCredentialSchema(schema, TRIGGER_OPTION_CONFIG),
        ),
      },
      parameters: getRecordArray(subscriptionConstructor, 'parameters').map((parameter) =>
        normalizeTriggerParameterSchema(parameter, TRIGGER_OPTION_CONFIG),
      ),
    },
    subscription_schema: getRecordArray(value, 'subscription_schema').map((parameter) =>
      normalizeTriggerParameterSchema(parameter, TRIGGER_OPTION_CONFIG),
    ),
  }
}

type InstalledPluginResponse =
  | PluginCategoryInstalledPluginResponse
  | PluginEntity
  | PluginInstallationItemResponse

const normalizePluginDeclaration = (plugin: InstalledPluginResponse): PluginDeclaration => {
  const { declaration } = plugin
  return {
    plugin_unique_identifier: plugin.plugin_unique_identifier,
    version: declaration.version,
    author: declaration.author ?? '',
    icon: declaration.icon,
    icon_dark: declaration.icon_dark ?? undefined,
    name: declaration.name,
    category: normalizePluginCategory(declaration.category),
    label: normalizeI18nObject(declaration.label, declaration.name),
    description: normalizeI18nObject(declaration.description, declaration.name),
    created_at: declaration.created_at,
    resource: declaration.resource,
    plugins: declaration.plugins,
    verified: declaration.verified ?? false,
    endpoint: isRecord(declaration.endpoint)
      ? zEndpointProviderDeclarationResponse.parse(declaration.endpoint)
      : undefined,
    tool: normalizePluginToolDeclaration(declaration.tool),
    datasource:
      declaration.datasource == null
        ? declaration.datasource
        : zDatasourceProviderEntity.parse(declaration.datasource),
    model: declaration.model,
    tags: declaration.tags ?? [],
    agent_strategy:
      declaration.agent_strategy == null
        ? declaration.agent_strategy
        : zAgentStrategyProviderEntity.parse(declaration.agent_strategy),
    meta: {
      version: getString(declaration.meta.version) || declaration.version,
      minimum_dify_version: getString(declaration.meta.minimum_dify_version) || undefined,
    },
    trigger: normalizePluginTriggerDeclaration(declaration.trigger, declaration.name),
  }
}

export const normalizeInstalledPluginDetail = (plugin: InstalledPluginResponse): PluginDetail => {
  const declaration = normalizePluginDeclaration(plugin)

  return {
    id: plugin.id,
    created_at: plugin.created_at,
    updated_at: plugin.updated_at,
    name: declaration.name,
    plugin_id: plugin.plugin_id,
    plugin_unique_identifier: plugin.plugin_unique_identifier,
    declaration,
    installation_id: plugin.id,
    tenant_id: plugin.tenant_id,
    endpoints_setups: plugin.endpoints_setups,
    endpoints_active: plugin.endpoints_active,
    version: plugin.version,
    latest_version: plugin.version,
    latest_unique_identifier: plugin.plugin_unique_identifier,
    source: normalizePluginSource(plugin.source),
    meta: normalizePluginMeta(plugin.meta),
    status: 'active',
    deprecated_reason: '',
    alternative_plugin_id: '',
  }
}

type UseInstalledPluginListOptions = {
  category?: PluginCategoryEnum
  enabled?: boolean
  filters?: InstalledPluginListFilters
  gcTime?: number
  pageSize?: number
  staleTime?: number
}

type PluginCategoryListLanguage = NonNullable<
  NonNullable<GetWorkspacesCurrentPluginByCategoryListData['query']>['language']
>

type InstalledPluginListFilters = {
  language?: PluginCategoryListLanguage
  query?: string
  tags?: string[]
}

export const normalizePluginCategoryListLanguage = (locale: string): PluginCategoryListLanguage => {
  switch (locale) {
    case 'zh_Hans':
    case 'ja_JP':
    case 'pt_BR':
    case 'en_US':
      return locale
    default:
      return 'en_US'
  }
}

const getInstalledPluginCategoryListInfiniteOptions = ({
  category,
  filters,
  pageSize,
}: {
  category: PluginCategoryEnum
  filters?: InstalledPluginListFilters
  pageSize: number
}) => {
  return consoleQuery.workspaces.current.plugin.byCategory.list.get.infiniteOptions({
    input: (pageParam) => ({
      params: { category },
      query: {
        page: Number(pageParam),
        page_size: pageSize,
        ...(filters?.query ? { query: filters.query } : {}),
        ...(filters?.tags?.length ? { tags: filters.tags } : {}),
        ...(filters?.language ? { language: filters.language } : {}),
      },
    }),
    getNextPageParam: (lastPage, pages) => (lastPage.has_more ? pages.length + 1 : undefined),
    initialPageParam: 1,
  })
}

const getInstalledPluginCategoryListQueryKey = (
  category: PluginCategoryEnum,
  pageSize: number,
  filters?: InstalledPluginListFilters,
) => {
  return getInstalledPluginCategoryListInfiniteOptions({
    category,
    filters,
    pageSize,
  }).queryKey
}

export const useInstalledPluginList = (options: UseInstalledPluginListOptions = {}) => {
  const { category, enabled = true, filters, gcTime, pageSize = 100, staleTime } = options
  const categoryQuery = useInfiniteQuery({
    ...getInstalledPluginCategoryListInfiniteOptions({
      category: category ?? PluginCategoryEnum.tool,
      filters,
      pageSize,
    }),
    enabled: enabled && !!category,
    gcTime,
    staleTime,
  })
  const legacyQuery = useInfiniteQuery({
    ...consoleQuery.workspaces.current.plugin.list.get.infiniteOptions({
      input: (pageParam) => ({
        query: {
          page: Number(pageParam),
          page_size: pageSize,
        },
      }),
      getNextPageParam: (lastPage, pages) =>
        pages.length * pageSize < lastPage.total ? pages.length + 1 : undefined,
      initialPageParam: 1,
    }),
    enabled: enabled && !category,
    gcTime,
    staleTime,
  })
  const { data, error, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isSuccess } =
    category ? categoryQuery : legacyQuery

  const categoryData = category
    ? (data as InfiniteData<PluginCategoryListResponse, number> | undefined)
    : undefined
  const legacyData = category
    ? undefined
    : (data as InfiniteData<PluginListResponse, number> | undefined)
  const plugins: PluginDetail[] = categoryData
    ? categoryData.pages.flatMap((page) => page.plugins.map(normalizeInstalledPluginDetail))
    : (legacyData?.pages.flatMap((page) => page.plugins.map(normalizeInstalledPluginDetail)) ?? [])
  // The Built-in Tools panel still consumes its legacy Collection model. Keep the
  // API-contract boundary narrow until that presentation model is migrated.
  const builtinTools = categoryData?.pages[0]?.builtin_tools as Collection[] | undefined
  const total = legacyData?.pages[0]?.total ?? plugins.length

  return {
    data: enabled
      ? {
          plugins,
          builtin_tools: builtinTools ?? [],
          total,
        }
      : undefined,
    isLastPage: !hasNextPage,
    loadNextPage: () => {
      fetchNextPage()
    },
    isLoading,
    isFetching: isFetchingNextPage,
    error,
    isSuccess,
  }
}

export const useRemoveFilteredInstalledPluginPageOnUnmount = (
  category: PluginCategoryEnum | undefined,
  pageSize: number,
  filters?: InstalledPluginListFilters,
) => {
  const queryClient = useQueryClient()
  const hasActiveFilters = !!filters?.query || !!filters?.tags?.length

  useEffect(() => {
    if (!category || !hasActiveFilters) return

    const queryKey = getInstalledPluginCategoryListQueryKey(category, pageSize, filters)

    return () => queryClient.removeQueries({ queryKey, exact: true })
  }, [category, filters, hasActiveFilters, pageSize, queryClient])
}

export const useInvalidateInstalledPluginList = () => {
  const queryClient = useQueryClient()
  return useCallback(
    (category?: PluginCategoryEnum) => invalidateInstalledPluginList(queryClient, category),
    [queryClient],
  )
}

function getBundleTaskIcon(
  dependency: Dependency,
  plugin: Plugin | undefined,
  identifier: string,
): PluginTaskIcon | undefined {
  if (dependency.type === 'package')
    return plugin?.from === 'package' && plugin.plugin_id === identifier
      ? plugin
      : (dependency as PackageDependency).value.manifest
  if (!plugin) return undefined
  if (dependency.type === 'github')
    return plugin.plugin_id === identifier || plugin.latest_package_identifier === identifier
      ? plugin
      : undefined
  if (plugin.plugin_id !== identifier.split(':')[0]) return undefined
  return { category: plugin.category, ...getMarketplaceReleaseIcons(plugin, identifier) }
}

export const useInstallOrUpdate = ({
  onSuccess,
}: {
  onSuccess?: (res: InstallStatusResponse[]) => void
}) => {
  const queryClient = useQueryClient()
  const { mutateAsync: uploadFromGitHub } = useMutation(
    consoleQuery.workspaces.current.plugin.upload.github.post.mutationOptions(),
  )
  const { mutateAsync: installFromGitHub } = useMutation(
    consoleQuery.workspaces.current.plugin.install.github.post.mutationOptions(),
  )
  const { mutateAsync: installFromMarketplace } = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions(),
  )
  const { mutateAsync: installFromPackage } = useMutation(
    consoleQuery.workspaces.current.plugin.install.pkg.post.mutationOptions(),
  )
  const { mutateAsync: uninstallExistingPlugin } = useMutation(
    consoleQuery.workspaces.current.plugin.uninstall.post.mutationOptions(),
  )
  const { mutateAsync: upgradeFromMarketplace } = useMutation(
    consoleQuery.workspaces.current.plugin.upgrade.marketplace.post.mutationOptions(),
  )

  return useMutation({
    mutationFn: (data: {
      payload: Dependency[]
      plugin: Plugin[]
      installedInfo: Record<string, VersionInfo>
    }) => {
      const { payload, plugin, installedInfo } = data

      return Promise.all(
        payload.map(async (item, i) => {
          try {
            const orgAndName = `${plugin[i]?.org || plugin[i]?.author}/${plugin[i]?.name}`
            const installedPayload = installedInfo[orgAndName]
            const isInstalled = !!installedPayload
            let uniqueIdentifier = ''
            let taskId = ''
            let isFinishedInstallation = false

            if (item.type === 'github') {
              const data = item as GitHubItemAndMarketPlaceDependency
              // From local bundle don't have data.value.github_plugin_unique_identifier
              uniqueIdentifier = data.value.github_plugin_unique_identifier!
              if (!uniqueIdentifier) {
                const { unique_identifier } = await uploadFromGitHub({
                  body: {
                    repo: data.value.repo!,
                    version: data.value.release! || data.value.version!,
                    package: data.value.packages! || data.value.package!,
                  },
                })
                uniqueIdentifier = data.value.github_plugin_unique_identifier! || unique_identifier
                // has the same version, but not installed
                if (uniqueIdentifier === installedPayload?.uniqueIdentifier) {
                  return {
                    status: TaskStatus.success,
                    taskId: '',
                    uniqueIdentifier: '',
                  }
                }
              }
              if (!isInstalled) {
                const response = await installFromGitHub({
                  body: {
                    repo: data.value.repo!,
                    version: data.value.release! || data.value.version!,
                    package: data.value.packages! || data.value.package!,
                    plugin_unique_identifier: uniqueIdentifier,
                  },
                })
                const { task_id, all_installed } = response
                taskId = task_id
                isFinishedInstallation = all_installed
              }
            }
            if (item.type === 'marketplace') {
              const data = item as GitHubItemAndMarketPlaceDependency
              uniqueIdentifier =
                plugin[i]?.plugin_unique_identifier ||
                data.value.marketplace_plugin_unique_identifier ||
                data.value.plugin_unique_identifier ||
                (plugin[i]?.latest_package_identifier ?? '') ||
                (plugin[i]?.plugin_id ?? '')
              if (uniqueIdentifier === installedPayload?.uniqueIdentifier) {
                return {
                  status: TaskStatus.success,
                  taskId: '',
                  uniqueIdentifier: '',
                }
              }
              if (!isInstalled) {
                const response = await installFromMarketplace({
                  body: {
                    plugin_unique_identifiers: [uniqueIdentifier],
                  },
                })
                const { task_id, all_installed } = response
                taskId = task_id
                isFinishedInstallation = all_installed
              }
            }
            if (item.type === 'package') {
              const data = item as PackageDependency
              uniqueIdentifier = data.value.unique_identifier
              if (uniqueIdentifier === installedPayload?.uniqueIdentifier) {
                return {
                  status: TaskStatus.success,
                  taskId: '',
                  uniqueIdentifier: '',
                }
              }
              if (!isInstalled) {
                const response = await installFromPackage({
                  body: {
                    plugin_unique_identifiers: [uniqueIdentifier],
                  },
                })
                const { task_id, all_installed } = response
                taskId = task_id
                isFinishedInstallation = all_installed
              }
            }
            if (isInstalled) {
              if (item.type === 'package') {
                await uninstallExistingPlugin({
                  body: {
                    plugin_installation_id: installedPayload.installedId,
                    preserve_credentials: true,
                  },
                })
                const response = await installFromPackage({
                  body: {
                    plugin_unique_identifiers: [uniqueIdentifier],
                  },
                })
                const { task_id, all_installed } = response
                taskId = task_id
                isFinishedInstallation = all_installed
              } else {
                const response = await upgradeFromMarketplace({
                  body: {
                    original_plugin_unique_identifier: installedPayload?.uniqueIdentifier,
                    new_plugin_unique_identifier: uniqueIdentifier,
                  },
                })
                const { task_id, all_installed } = response
                taskId = task_id
                isFinishedInstallation = all_installed
              }
            }
            if (isFinishedInstallation) {
              return {
                status: TaskStatus.success,
                taskId: '',
                uniqueIdentifier: '',
              }
            } else {
              const declaration = getBundleTaskIcon(item, plugin[i], uniqueIdentifier)
              if (declaration)
                rememberStartedTaskIcon(queryClient, taskId, uniqueIdentifier, declaration)
              return {
                status: TaskStatus.running,
                taskId,
                uniqueIdentifier,
              }
            }
          } catch {
            return Promise.resolve({ status: TaskStatus.failed, taskId: '', uniqueIdentifier: '' })
          }
        }),
      )
    },
    onSuccess,
  })
}

const areStringArraysEqual = (left: string[], right: string[]) => {
  return left.length === right.length && left.every((value, index) => value === right[index])
}

const arePermissionsEqual = (left: Permissions | undefined, right: Permissions | undefined) => {
  return (
    left?.install_permission === right?.install_permission &&
    left?.debug_permission === right?.debug_permission
  )
}

const areAutoUpgradeSettingsEqual = (
  left: AutoUpdateConfig | undefined,
  right: AutoUpdateConfig | undefined,
) => {
  return (
    left?.strategy_setting === right?.strategy_setting &&
    left?.upgrade_time_of_day === right?.upgrade_time_of_day &&
    left?.upgrade_mode === right?.upgrade_mode &&
    areStringArraysEqual(left?.exclude_plugins ?? [], right?.exclude_plugins ?? []) &&
    areStringArraysEqual(left?.include_plugins ?? [], right?.include_plugins ?? [])
  )
}

export const useMutationPluginPermissionSettings = ({
  onSuccess,
}: {
  onSuccess?: () => void
} = {}) => {
  const mutation = useMutation(
    consoleQuery.workspaces.current.plugin.permission.change.post.mutationOptions(
      onSuccess ? { onSuccess: () => onSuccess() } : undefined,
    ),
  )

  return {
    ...mutation,
    mutate: (payload: Permissions) => mutation.mutate({ body: payload }),
    mutateAsync: (payload: Permissions) => mutation.mutateAsync({ body: payload }),
  }
}

export const useMutationPluginAutoUpgradeSettings = ({
  category,
  onSuccess,
}: {
  category: PluginCategoryEnum
  onSuccess?: () => void
}) => {
  const mutation = useMutation(
    consoleQuery.workspaces.current.plugin.autoUpgrade.change.post.mutationOptions(
      onSuccess ? { onSuccess: () => onSuccess() } : undefined,
    ),
  )

  return {
    ...mutation,
    mutate: (payload: AutoUpdateConfig) =>
      mutation.mutate({ body: { category, auto_upgrade: payload } }),
    mutateAsync: (payload: AutoUpdateConfig) =>
      mutation.mutateAsync({ body: { category, auto_upgrade: payload } }),
  }
}

export const useMutationReferenceSettings = ({
  category,
  currentReferenceSetting,
  onSuccess,
}: {
  category: PluginCategoryEnum
  currentReferenceSetting?: ReferenceSetting
  onSuccess?: () => void
}) => {
  const permission = useMutation(
    consoleQuery.workspaces.current.plugin.permission.change.post.mutationOptions(),
  )
  const autoUpgrade = useMutation(
    consoleQuery.workspaces.current.plugin.autoUpgrade.change.post.mutationOptions(),
  )

  const mutate = (payload: ReferenceSetting) => {
    const saves: Array<Promise<unknown>> = []
    if (!arePermissionsEqual(payload.permission, currentReferenceSetting?.permission))
      saves.push(permission.mutateAsync({ body: payload.permission }))
    if (!areAutoUpgradeSettingsEqual(payload.auto_upgrade, currentReferenceSetting?.auto_upgrade))
      saves.push(
        autoUpgrade.mutateAsync({ body: { category, auto_upgrade: payload.auto_upgrade } }),
      )
    // Failures are reported by the mutation cache.
    Promise.all(saves).then(
      () => onSuccess?.(),
      () => {},
    )
  }

  return { mutate, isPending: permission.isPending || autoUpgrade.isPending }
}

export const usePluginTaskList = (category?: string) => {
  const initializedRef = useRef(false)
  const queryClient = useQueryClient()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManagement = hasPermission(workspacePermissionKeys, 'plugin.install')
  const pluginTaskQuery = useQuery(pluginTaskListQueryOptions({ enabled: canManagement }))
  const {
    data,
    error,
    isError,
    isPending,
    isLoading,
    isFetching,
    isFetched,
    isFetchedAfterMount,
    isRefetching,
    isSuccess,
    isPlaceholderData,
    isStale,
    status,
    fetchStatus,
    dataUpdatedAt,
    errorUpdatedAt,
    failureCount,
    failureReason,
    errorUpdateCount,
    refetch,
  } = pluginTaskQuery

  useEffect(() => {
    // After first fetch, refresh plugin list each time all tasks are done
    // Skip initialization period, because the query cache is not updated yet
    if (!initializedRef.current) {
      initializedRef.current = true
      return
    }

    if (isRefetching) return

    const lastData = cloneDeep(data)
    const taskDone = lastData?.tasks.every(
      (task) => task.status === TaskStatus.success || task.status === TaskStatus.failed,
    )
    const taskAllFailed = lastData?.tasks.every((task) => task.status === TaskStatus.failed)
    const refreshCategory = Object.values(PluginCategoryEnum).find(
      (pluginCategory) => pluginCategory === category,
    )
    if (taskDone && lastData?.tasks.length && !taskAllFailed)
      refreshPluginList(
        queryClient,
        refreshCategory ? { category: refreshCategory } : undefined,
        !refreshCategory,
      )
  }, [category, data, isRefetching, queryClient])

  const invalidatePluginTasks = useCallback(
    () =>
      invalidateQueryKeys(queryClient, [
        consoleQuery.workspaces.current.plugin.tasks.get.queryKey({
          input: pluginTaskListInput,
        }),
      ]).then(() => undefined),
    [queryClient],
  )

  const handleInstallTaskStart = useCallback(
    (
      response: PluginInstallTaskStartResponse,
      presentation?: { identifier: string; declaration: PluginTaskIcon },
    ) => {
      if (response.all_installed) return
      if (presentation)
        rememberStartedTaskIcon(
          queryClient,
          response.task_id,
          presentation.identifier,
          presentation.declaration,
        )

      upsertStartedPluginTask(consoleQuery, queryClient, response)
      void invalidatePluginTasks()
    },
    [invalidatePluginTasks, queryClient],
  )

  return {
    data,
    error,
    isError,
    isPending,
    isLoading,
    isFetching,
    isFetched,
    isFetchedAfterMount,
    isRefetching,
    isSuccess,
    isPlaceholderData,
    isStale,
    status,
    fetchStatus,
    dataUpdatedAt,
    errorUpdatedAt,
    failureCount,
    failureReason,
    errorUpdateCount,
    refetch,
    pluginTasks: data?.tasks || [],
    invalidatePluginTasks,
    handleInstallTaskStart,
  }
}
