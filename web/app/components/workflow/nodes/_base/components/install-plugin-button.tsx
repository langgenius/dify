import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { MouseEventHandler } from 'react'
import type { DistributiveOmit } from '@/types/distributive'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import checkTaskStatus from '@/app/components/plugins/install-plugin/base/check-task-status'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import { TaskStatus } from '@/app/components/plugins/types'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { installedPluginsByIdsQueryOptions } from '@/service/plugin-list-queries'
import { invalidateQueryKeys } from '@/service/query-invalidation'

type InstallPluginButtonProps = DistributiveOmit<ButtonProps, 'children' | 'loading'> & {
  uniqueIdentifier: string
  extraIdentifiers?: string[]
  onSuccess?: () => void
}

export const InstallPluginButton = (props: InstallPluginButtonProps) => {
  const { className, uniqueIdentifier, extraIdentifiers = [], onSuccess, ...rest } = props
  const { t } = useTranslation(['workflowAgent'])
  const { canInstallPlugin } = useWorkspacePluginInstallPermission()
  const identifiers = Array.from(
    new Set(
      [uniqueIdentifier, ...extraIdentifiers].filter((item): item is string => Boolean(item)),
    ),
  )
  const manifestQueryOptions = installedPluginsByIdsQueryOptions({
    pluginIds: identifiers,
    enabled: identifiers.length > 0,
  })
  const manifest = useQuery(manifestQueryOptions)
  const queryClient = useQueryClient()
  const install = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions(),
  )
  const [isTracking, setIsTracking] = useState(false)
  const isLoading = manifest.isLoading || install.isPending || isTracking
  const handleInstall: MouseEventHandler = (e) => {
    e.stopPropagation()
    if (isLoading) return
    setIsTracking(true)
    const body = { plugin_unique_identifiers: [uniqueIdentifier] }
    install.mutate(
      { body },
      {
        onSuccess: (response) => {
          void (async () => {
            const finish = async () => {
              // Marketplace installs only seed the task list; the button reads the installed lookup.
              await invalidateQueryKeys(queryClient, [manifestQueryOptions.queryKey])
              onSuccess?.()
              setIsTracking(false)
              install.reset()
            }

            if (!response) {
              await finish()
              return
            }

            if (response.all_installed) {
              await finish()
              return
            }

            const { check } = checkTaskStatus()
            try {
              const { status } = await check({
                taskId: response.task_id,
                pluginUniqueIdentifier: uniqueIdentifier,
              })

              if (status === TaskStatus.failed) {
                setIsTracking(false)
                install.reset()
                return
              }

              await finish()
            } catch (error) {
              reportRequestError(error)
              setIsTracking(false)
              install.reset()
            }
          })()
        },
        onError: () => {
          setIsTracking(false)
          install.reset()
        },
      },
    )
  }
  if (!canInstallPlugin || !manifest.data) return null
  const identifierSet = new Set(identifiers)
  const isInstalled = manifest.data.plugins.some(
    (plugin) =>
      identifierSet.has(plugin.id) ||
      (plugin.plugin_unique_identifier && identifierSet.has(plugin.plugin_unique_identifier)) ||
      (plugin.plugin_id && identifierSet.has(plugin.plugin_id)),
  )
  if (isInstalled) return null
  return (
    <Button
      variant="secondary"
      disabled={isLoading}
      {...rest}
      onClick={handleInstall}
      className={cn('flex items-center', className)}
    >
      {!isLoading
        ? t(($) => $['nodes.agent.pluginInstaller.install'], { ns: 'workflowAgent' })
        : t(($) => $['nodes.agent.pluginInstaller.installing'], { ns: 'workflowAgent' })}
      {!isLoading ? (
        <span className="i-ri-install-line size-3.5" />
      ) : (
        <span className="i-ri-loader-2-line size-3.5 animate-spin" />
      )}
    </Button>
  )
}
