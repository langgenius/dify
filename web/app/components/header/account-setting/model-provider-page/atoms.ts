import type { ModelProvider } from './declarations'
import { atom, useAtomValue, useSetAtom } from 'jotai'
import { selectAtom } from 'jotai/utils'
import { useCallback, useMemo } from 'react'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { hasPermission } from '@/utils/permission'
import { CustomConfigurationStatusEnum } from './declarations'

export const canConfigureModelsAtom = atom((get) =>
  hasPermission(get(workspacePermissionKeysAtom), 'plugin.model_config'),
)

const expandedAtom = atom<Record<string, boolean>>({})

export function useModelProviderListExpanded(providerName: string) {
  return useAtomValue(
    useMemo(() => selectAtom(expandedAtom, (s) => !!s[providerName]), [providerName]),
  )
}

export function useSetModelProviderListExpanded(providerName: string) {
  const set = useSetAtom(expandedAtom)
  return useCallback(
    (expanded: boolean) => set((prev) => ({ ...prev, [providerName]: expanded })),
    [providerName, set],
  )
}

/** Shows a provider's models after a write changed them, if its own configuration is in use. */
export function useRevealProviderModels() {
  const set = useSetAtom(expandedAtom)
  return useCallback(
    ({ provider, custom_configuration }: ModelProvider) => {
      if (custom_configuration.status === CustomConfigurationStatusEnum.active)
        set((prev) => ({ ...prev, [provider]: true }))
    },
    [set],
  )
}
