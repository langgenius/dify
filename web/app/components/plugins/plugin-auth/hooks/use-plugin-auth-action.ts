import type { PluginPayload } from '../types'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import {
  useSetPluginDefaultCredentialHook,
  useUpdatePluginCredentialHook,
} from '../hooks/use-credential'

export const usePluginAuthAction = (pluginPayload: PluginPayload, onUpdate?: () => void) => {
  const { t } = useTranslation(['common'])
  const { mutateAsync: setDefaultCredential, isPending: isSettingDefault } =
    useSetPluginDefaultCredentialHook(pluginPayload)
  const { mutateAsync: updateCredential, isPending: isRenaming } =
    useUpdatePluginCredentialHook(pluginPayload)
  const doingAction = isSettingDefault || isRenaming
  const runAction = async (action: () => Promise<unknown>) => {
    if (doingAction) return
    try {
      await action()
    } catch {
      // The mutation cache reports the error.
      return
    }
    toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
    onUpdate?.()
  }

  return {
    doingAction,
    handleSetDefault: (id: string) => runAction(() => setDefaultCredential(id)),
    handleRename: (payload: { credential_id: string; name: string }) =>
      runAction(() => updateCredential(payload)),
  }
}
