import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type { CredentialDialogPayload } from './handle'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useRefreshModel } from '../hooks'

/** What follows every successful save, whether or not the dialog is still mounted. */
export function useCredentialSaved({ provider, credential, onSave }: CredentialDialogPayload) {
  const { t } = useTranslation(['common'])
  const { handleRefreshModel } = useRefreshModel()

  return (saved: ParserCredentialCreate) => {
    toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
    handleRefreshModel(provider, undefined, !credential)
    onSave?.(credential, saved)
  }
}
