import type { Plugin } from '@/app/components/plugins/types'
import { createContext, use } from 'react'

/** What a card's `DialogTrigger` hands to the detail dialog of its list. */
export type PluginDetailPayload = {
  /** Left out while the list does not know it yet. */
  isInstalled?: boolean
  plugin: Plugin
}

export const InstallPluginContext = createContext<((plugin: Plugin) => void) | null>(null)

export function useInstallPlugin() {
  const installPlugin = use(InstallPluginContext)
  if (!installPlugin) throw new Error('useInstallPlugin must be used within PluginListDialogs')
  return installPlugin
}
