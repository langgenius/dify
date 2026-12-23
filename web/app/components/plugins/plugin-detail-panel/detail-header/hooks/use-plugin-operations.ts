'use client'

import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { PluginDetail } from '../../../types'
import type { ModalStates } from './use-detail-header-state'
import type { UpdatePluginPayload } from '@/app/components/plugins/types'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import useRefreshPluginList from '@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { PluginSource } from '../../../types'
import { beginGitHubPluginIntent } from '../../../update-plugin/check-github-update'
import { useGitHubPluginUpdate } from '../../../update-plugin/use-github-plugin-update'

type UsePluginOperationsParams = {
  canDeletePlugin?: boolean
  canUpdatePlugin?: boolean
  detail: PluginDetail
  modalStates: ModalStates
  onUpdate?: (isDelete?: boolean) => void | Promise<void>
}

type UsePluginOperationsReturn = {
  handleUpdate: () => Promise<void>
  handleUpdatedFromMarketplace: () => Promise<void>
  handleDelete: () => void
  githubDialog: DialogHandle<UpdatePluginPayload> | null
  showCheckVersion: boolean
  requiresUpgrade: boolean
  deleting: boolean
}

export const usePluginOperations = ({
  canDeletePlugin = true,
  canUpdatePlugin = true,
  detail,
  modalStates,
  onUpdate,
}: UsePluginOperationsParams): UsePluginOperationsReturn => {
  const queryClient = useQueryClient()
  const { githubDialog, checkUpdate, showCheckVersion, requiresUpgrade } = useGitHubPluginUpdate(
    canUpdatePlugin && detail.source === PluginSource.github,
  )
  const { refreshPluginList } = useRefreshPluginList()

  const isFromMarketplace = detail.source === PluginSource.marketplace
  const { id, plugin_id } = detail
  const { category, name } = detail.declaration || detail
  const handlePluginUpdated = useCallback(
    async (isDelete?: boolean) => {
      void invalidateQueryKeys(queryClient, [
        consoleQuery.workspaces.current.plugin.list.installations.ids.post.key(),
      ])
      await onUpdate?.(isDelete)
    },
    [onUpdate, queryClient],
  )

  const handleUpdate = async () => {
    if (!canUpdatePlugin) return
    if (isFromMarketplace) {
      beginGitHubPluginIntent(queryClient)
      modalStates.showUpdateModal()
      return
    }
    if (detail.source === PluginSource.github) await checkUpdate(detail)
  }

  const remove = useMutation(
    consoleQuery.workspaces.current.plugin.uninstall.post.mutationOptions({
      onSuccess: async (response) => {
        if (!response.success) return
        await handlePluginUpdated(true)
        refreshPluginList({ category })
        trackEvent('plugin_uninstalled', { plugin_id, plugin_name: name })
        modalStates.hideDeleteConfirm()
      },
    }),
  )
  const handleDelete = () => {
    if (!canDeletePlugin) return
    remove.mutate({ body: { plugin_installation_id: id, preserve_credentials: false } })
  }

  return {
    handleUpdate,
    handleUpdatedFromMarketplace: handlePluginUpdated,
    handleDelete,
    githubDialog,
    showCheckVersion,
    requiresUpgrade,
    deleting: remove.isPending,
  }
}
