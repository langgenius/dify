import type { PluginsSearchParams } from '@dify/contracts/marketplace'
import type { DefaultModel } from './declarations'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { uniqBy } from 'es-toolkit/array'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { useMarketplacePluginsByCollectionId } from '@/app/components/plugins/marketplace/hooks'
import {
  MARKETPLACE_PANEL_CACHE_OPTIONS,
  useMarketplacePlugins,
} from '@/app/components/plugins/marketplace/query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { getModelLanguage } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'
import { ModelStatusEnum, ModelTypeEnum } from './declarations'
import { modelProviderDetailsQueryOptions } from './utils'

export const useLanguage = () => {
  const locale = useLocale()
  return getModelLanguage(locale)
}

type ModelQueryOptions = {
  enabled?: boolean
}

export const useDefaultModel = (
  type: ModelTypeEnum,
  { enabled = true }: ModelQueryOptions = {},
) => {
  const { data, refetch, isPending } = useQuery(
    consoleQuery.workspaces.current.defaultModel.get.queryOptions({
      input: { query: { model_type: type } },
      enabled,
    }),
  )

  return {
    // An unset default model comes back as null.
    data: data?.data ?? undefined,
    mutate: refetch,
    isLoading: enabled && isPending,
  }
}

export const getCurrentProviderAndModel = <
  TProvider extends { models: Array<{ model: string }>; provider: string },
>(
  modelList: TProvider[],
  defaultModel?: DefaultModel,
) => {
  const currentProvider = modelList.find((provider) => provider.provider === defaultModel?.provider)
  const currentModel: TProvider['models'][number] | undefined = currentProvider?.models.find(
    (model) => model.model === defaultModel?.model,
  )

  return {
    currentProvider,
    currentModel,
  }
}

export { getCurrentProviderAndModel as useCurrentProviderAndModel }

export const useTextGenerationCurrentProviderAndModelAndModelList = (
  defaultModel?: DefaultModel,
) => {
  const { data: textGenerationModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textGeneration } },
      select: (response) => response.data,
    }),
  )
  const activeTextGenerationModelList = textGenerationModelList.filter(
    (model) => model.status === ModelStatusEnum.active,
  )
  const { currentProvider, currentModel } = getCurrentProviderAndModel(
    textGenerationModelList,
    defaultModel,
  )

  return {
    currentProvider,
    currentModel,
    textGenerationModelList,
    activeTextGenerationModelList,
  }
}

export const useModelListAndDefaultModel = (type: ModelTypeEnum) => {
  const { data: modelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: type } },
      select: (response) => response.data,
    }),
  )
  const { data: defaultModel } = useDefaultModel(type)

  return {
    modelList,
    defaultModel,
  }
}

export const useModelListAndDefaultModelAndCurrentProviderAndModel = (type: ModelTypeEnum) => {
  const { modelList, defaultModel } = useModelListAndDefaultModel(type)
  const { currentProvider, currentModel } = getCurrentProviderAndModel(modelList, {
    provider: defaultModel?.provider.provider || '',
    model: defaultModel?.model || '',
  })

  return {
    modelList,
    defaultModel,
    currentProvider,
    currentModel,
  }
}

/** Loads the provider's details on demand and reports a failed load once, itself. */
export const useLazyModelProviderDetail = (providerName: string) => {
  const { t } = useTranslation(['common'])
  const [enabled, setEnabled] = useState(false)
  const queryClient = useQueryClient()
  const { data, isFetching } = useQuery({
    ...modelProviderDetailsQueryOptions(),
    enabled,
  })
  const providerDetail = data?.data.find((provider) => provider.provider === providerName)

  const loadProviderDetail = useCallback(async () => {
    setEnabled(true)
    try {
      const response = await queryClient.query({
        ...modelProviderDetailsQueryOptions(),
        meta: { errorToast: false },
      })
      const detail = response.data.find((provider) => provider.provider === providerName)
      if (!detail) toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
      return detail
    } catch (error) {
      reportRequestError(error)
      return undefined
    }
  }, [providerName, queryClient, t])

  return {
    providerDetail,
    loadProviderDetail,
    isProviderDetailEnabled: enabled,
    isLoadingProviderDetail: enabled && isFetching,
  }
}

/** What the Marketplace offers besides the installed plugins, which are unknown until they load. */
export const useMarketplaceAllPlugins = (
  searchText: string,
  installedPluginIds: string[] | undefined,
  enabled = true,
) => {
  const { plugins: collectionPlugins, isLoading: isCollectionLoading } =
    useMarketplacePluginsByCollectionId(enabled ? '__model-settings-pinned-models' : undefined)
  // Typing waits 500 ms before searching; clearing the search lists the whole category at once.
  const debouncedSearchText = useDebouncedValue(searchText, 500)
  const query = searchText && debouncedSearchText

  let searchParams: PluginsSearchParams | undefined
  // A search returns one page, so installed plugins must not take up its places.
  if (enabled && query && installedPluginIds)
    searchParams = {
      query,
      category: PluginCategoryEnum.model,
      exclude: installedPluginIds,
      type: 'plugin',
      sort_by: 'install_count',
      sort_order: 'DESC',
    }
  // The whole category needs no exclusion on the server and starts loading right away.
  if (enabled && !query)
    searchParams = {
      query: '',
      category: PluginCategoryEnum.model,
      type: 'plugin',
      page_size: 1000,
      sort_by: 'install_count',
      sort_order: 'DESC',
    }
  const {
    data,
    isLoading: isSearchLoading,
    isLoadingError,
    refetch,
  } = useMarketplacePlugins(searchParams, {
    keepPreviousResults: false,
    ...MARKETPLACE_PANEL_CACHE_OPTIONS,
  })
  const foundPlugins = data?.pages.flatMap((page) => page.plugins) ?? []
  const offeredPlugins = searchText ? foundPlugins : [...collectionPlugins, ...foundPlugins]

  return {
    plugins: uniqBy(enabled ? offeredPlugins : [], ({ plugin_id }) => plugin_id).filter(
      ({ plugin_id, type }) => type !== 'bundle' && !installedPluginIds?.includes(plugin_id),
    ),
    isLoading: enabled && (isCollectionLoading || isSearchLoading),
    isLoadingError,
    refetch,
  }
}
