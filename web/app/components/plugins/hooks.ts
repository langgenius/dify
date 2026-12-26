import type { CategoryKey, TagKey } from './constants'
import type { PluginDetail } from './types'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { categoryKeys, tagKeys } from './constants'
import { PluginCategoryEnum, PluginSource } from './types'

export type Tag = {
  name: TagKey
  label: string
}

export const useTags = () => {
  const { t } = useTranslation(['pluginTags'])

  const tags = useMemo(() => {
    return tagKeys.map((tag) => {
      return {
        name: tag,
        label: t(($) => $[`tags.${tag}`], { ns: 'pluginTags' }),
      }
    })
  }, [t])

  const tagsMap = useMemo(() => {
    return tags.reduce(
      (acc, tag) => {
        acc[tag.name] = tag
        return acc
      },
      {} as Record<string, Tag>,
    )
  }, [tags])

  const getTagLabel = useMemo(() => {
    return (name: string) => {
      if (!tagsMap[name]) return name
      return tagsMap[name].label
    }
  }, [tagsMap])

  return {
    tags,
    tagsMap,
    getTagLabel,
  }
}

type Category = {
  name: CategoryKey
  label: string
}

export const useCategories = () => {
  const { t } = useTranslation(['plugin'])

  const categoriesMap = useMemo(
    () =>
      categoryKeys.reduce(
        (acc, category) => {
          acc[category] = {
            name: category,
            label:
              category === PluginCategoryEnum.agent
                ? t(($) => $['categorySingle.agent'], { ns: 'plugin' })
                : t(($) => $[`categorySingle.${category}`], { ns: 'plugin' }),
          }
          return acc
        },
        {} as Record<string, Category>,
      ),
    [t],
  )

  return { categoriesMap }
}

const EMPTY_PLUGINS: PluginDetail[] = []

export function usePluginsWithLatestVersion(
  plugins: PluginDetail[] = EMPTY_PLUGINS,
): PluginDetail[] {
  const marketplacePluginIds = useMemo(
    () => plugins.filter((p) => p.source === PluginSource.marketplace).map((p) => p.plugin_id),
    [plugins],
  )

  const { data: latestVersionData } = useQuery(
    consoleQuery.workspaces.current.plugin.list.latestVersions.post.queryOptions({
      input: { body: { plugin_ids: marketplacePluginIds } },
      enabled: !!marketplacePluginIds.length,
      // The key holds every loaded plugin, so it changes with each page of the list.
      placeholderData: keepPreviousData,
    }),
  )

  return useMemo(() => {
    const versions = latestVersionData?.versions
    if (!versions) return plugins

    return plugins.map((plugin) => {
      const info = versions[plugin.plugin_id]
      if (!info) return plugin
      return {
        ...plugin,
        latest_version: info.version,
        latest_unique_identifier: info.unique_identifier,
        status: info.status,
        deprecated_reason: info.deprecated_reason,
        alternative_plugin_id: info.alternative_plugin_id,
      }
    })
  }, [plugins, latestVersionData])
}
