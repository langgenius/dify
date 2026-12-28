import type { UpdatePluginPayload } from '../types'
import type { GitHubPlugin } from './check-github-update'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { usePluginAccess } from '../plugin-access'
import { usePluginInstallAccess } from '../plugin-page/install-sources'
import { useOpenPluginPricing } from '../plugin-page/use-open-plugin-pricing'
import { beginGitHubPluginIntent, checkGitHubPluginUpdate } from './check-github-update'

export function useGitHubPluginUpdate(isFromGitHub: boolean) {
  const queryClient = useQueryClient()
  const { canUpdateFromGitHub } = usePluginAccess()
  const enabled = isFromGitHub && canUpdateFromGitHub
  const { github, offerUpgrade } = usePluginInstallAccess()
  const openPricing = useOpenPluginPricing()
  const [githubDialog] = useState(() => createDialogHandle<UpdatePluginPayload>())

  const checkUpdate = async (plugin: GitHubPlugin | (() => Promise<GitHubPlugin | undefined>)) => {
    if (!enabled) return
    if (!github) {
      if (offerUpgrade) {
        beginGitHubPluginIntent(queryClient)
        openPricing()
      }
      return
    }

    const isCurrent = beginGitHubPluginIntent(queryClient)
    const detail = typeof plugin === 'function' ? await plugin() : plugin
    if (!detail) return

    const update = await checkGitHubPluginUpdate(detail, isCurrent)
    if (update) githubDialog.openWithPayload(update)
  }

  return {
    githubDialog: enabled && github ? githubDialog : null,
    checkUpdate,
    showCheckVersion: enabled && (github || offerUpgrade),
    requiresUpgrade: enabled && !github && offerUpgrade,
  }
}
