'use client'

import type { Plugin } from '@/app/components/plugins/types'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import checkTaskStatus from '@/app/components/plugins/install-plugin/base/check-task-status'
import useRefreshPluginList from '@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list'
import { getMarketplaceReleaseIcons } from '@/app/components/plugins/install-plugin/utils'
import { TaskStatus } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { rememberStartedTaskIcon } from '@/service/console/plugin-task-cache'
import { getErrorMessage } from '@/utils/error-message'

export type SilentMarketplaceInstallResult =
  | { status: 'failed'; error?: string }
  | { status: 'success' }

const inFlightInstalls = new Map<string, Promise<SilentMarketplaceInstallResult>>()

const toErrorMessage = (error: unknown) => {
  if (typeof error === 'string' && error) return error
  return getErrorMessage(error)
}

export const useSilentMarketplaceInstall = () => {
  const client = useQueryClient()
  const { mutateAsync: installPackageFromMarketPlace } = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions(),
  )
  const { refreshPluginList } = useRefreshPluginList()

  const install = useCallback(
    (plugin: Plugin) => {
      const uniqueIdentifier = plugin.latest_package_identifier
      const inFlight = inFlightInstalls.get(uniqueIdentifier)
      if (inFlight) return inFlight

      const pending = (async (): Promise<SilentMarketplaceInstallResult> => {
        try {
          const response = await installPackageFromMarketPlace({
            body: { plugin_unique_identifiers: [uniqueIdentifier] },
          })
          if (response.all_installed) {
            refreshPluginList(plugin)
            return { status: 'success' }
          }
          if (!response.task_id) return { status: 'failed' }
          rememberStartedTaskIcon(client, response.task_id, uniqueIdentifier, {
            category: plugin.category,
            ...getMarketplaceReleaseIcons(plugin, uniqueIdentifier),
          })

          const { check } = checkTaskStatus()
          const { status, error } = await check({
            taskId: response.task_id,
            pluginUniqueIdentifier: uniqueIdentifier,
          })
          if (status === TaskStatus.failed) return { status: 'failed', error }

          refreshPluginList(plugin)
          return { status: 'success' }
        } catch (error) {
          return { status: 'failed', error: toErrorMessage(error) }
        }
      })().finally(() => {
        inFlightInstalls.delete(uniqueIdentifier)
      })

      inFlightInstalls.set(uniqueIdentifier, pending)
      return pending
    },
    [client, installPackageFromMarketPlace, refreshPluginList],
  )

  return { install }
}
