import type {
  PluginCategoryListResponse,
  PluginListResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { InfiniteData, QueryClient } from '@tanstack/react-query'
import type { PluginStatus, PluginTask, PluginTaskIcon } from '@/app/components/plugins/types'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { TaskStatus } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { usePluginTaskList } from '@/service/use-plugins'

const isUnfinishedStatus = (status: PluginStatus['status']) =>
  status === TaskStatus.pending || status === TaskStatus.running

function getLoadedCatalogIcons(queryClient: QueryClient, tasks: PluginTask[]) {
  const identifiers = new Set(
    tasks.flatMap((task) => task.plugins.map((plugin) => plugin.plugin_unique_identifier)),
  )
  const api = consoleQuery.workspaces.current.plugin
  const icons = new Map<string, { pluginId: string; icon: PluginTaskIcon }>()
  for (const key of [
    api.list.get.key({ type: 'infinite' }),
    api.byCategory.list.get.key({ type: 'infinite' }),
  ]) {
    const lists = queryClient.getQueriesData<
      InfiniteData<PluginListResponse | PluginCategoryListResponse>
    >({ queryKey: key })
    for (const [, list] of lists) {
      for (const page of list?.pages ?? []) {
        for (const entry of page.plugins) {
          if (!identifiers.has(entry.plugin_unique_identifier)) continue
          icons.set(entry.plugin_unique_identifier, {
            pluginId: entry.plugin_id,
            icon: entry.declaration,
          })
        }
      }
    }
  }
  return icons
}

export const usePluginTaskStatus = (open = false) => {
  const queryClient = useQueryClient()
  const { pluginTasks } = usePluginTaskList()
  const catalog =
    open && pluginTasks.length ? getLoadedCatalogIcons(queryClient, pluginTasks) : undefined
  const { mutateAsync } = useMutation(
    consoleQuery.workspaces.current.plugin.tasks.byTaskId.delete.byIdentifier.post.mutationOptions(),
  )
  const allPlugins = pluginTasks
    .map((task) =>
      task.plugins.map((plugin) => {
        const entry = catalog?.get(plugin.plugin_unique_identifier)
        return {
          ...plugin,
          catalogIcon: entry?.pluginId === plugin.plugin_id ? entry.icon : undefined,
          taskId: task.id,
        }
      }),
    )
    .flat()
  const errorPlugins: PluginStatus[] = []
  const successPlugins: PluginStatus[] = []
  const runningPlugins: PluginStatus[] = []

  allPlugins.forEach((plugin) => {
    if (isUnfinishedStatus(plugin.status)) runningPlugins.push(plugin)
    if (plugin.status === TaskStatus.failed) errorPlugins.push(plugin)
    if (plugin.status === TaskStatus.success) successPlugins.push(plugin)
  })

  const handleClearErrorPlugin = useCallback(
    async (taskId: string, pluginId: string) => {
      await mutateAsync({ params: { task_id: taskId, identifier: pluginId } })
    },
    [mutateAsync],
  )
  const totalPluginsLength = allPlugins.length
  const runningPluginsLength = runningPlugins.length
  const errorPluginsLength = errorPlugins.length
  const successPluginsLength = successPlugins.length

  const isInstalling =
    runningPluginsLength > 0 && errorPluginsLength === 0 && successPluginsLength === 0
  const isInstallingWithSuccess =
    runningPluginsLength > 0 && successPluginsLength > 0 && errorPluginsLength === 0
  const isInstallingWithError = runningPluginsLength > 0 && errorPluginsLength > 0
  const isSuccess = successPluginsLength === totalPluginsLength && totalPluginsLength > 0
  const isFailed =
    runningPluginsLength === 0 &&
    errorPluginsLength + successPluginsLength === totalPluginsLength &&
    totalPluginsLength > 0 &&
    errorPluginsLength > 0

  return {
    errorPlugins,
    successPlugins,
    runningPlugins,
    runningPluginsLength,
    errorPluginsLength,
    successPluginsLength,
    totalPluginsLength,
    isInstalling,
    isInstallingWithSuccess,
    isInstallingWithError,
    isSuccess,
    isFailed,
    handleClearErrorPlugin,
  }
}
