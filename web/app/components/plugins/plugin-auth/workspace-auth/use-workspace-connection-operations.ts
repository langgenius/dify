import type { ProviderConfigListResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ConnectionActionsDataSource } from '../connections/connection-actions'
import type { PluginPayload } from '../types'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { CredentialTypeEnum } from '../types'

type WorkspaceConnectionOperationsProps = {
  pluginPayload: PluginPayload
  canApiKey: boolean
  onUpdate: () => void
}

export const useWorkspaceConnectionOperations = ({
  pluginPayload,
  canApiKey,
  onUpdate,
}: WorkspaceConnectionOperationsProps): {
  apiKeySchema: ProviderConfigListResponse
  connectionActions: ConnectionActionsDataSource
} => {
  const { t } = useTranslation(['common'])
  const { canUseCredential, canManageCredential } = useCredentialPermissions()
  const providerApi = consoleQuery.workspaces.current.toolProvider.builtin.byProvider
  const params = { provider: pluginPayload.provider }
  const schema = useQuery(
    providerApi.credential.schema.byCredentialType.get.queryOptions({
      input: canApiKey
        ? { params: { ...params, credential_type: CredentialTypeEnum.API_KEY } }
        : skipToken,
      // The API key dialog shows the failure where the schema is needed.
      meta: { errorToast: false },
    }),
  )
  const renameCredential = useMutation(providerApi.update.post.mutationOptions())
  const setDefaultCredential = useMutation(providerApi.defaultCredential.post.mutationOptions())
  const deleteCredential = useMutation(providerApi.delete.post.mutationOptions())
  // Keep only a successful rename whose separate default-setting request still needs a retry.
  const pendingDefaultRenameRef = useRef<{ id: string; name: string } | undefined>(undefined)
  const canManageConnection: ConnectionActionsDataSource['canManageConnection'] = (credential) =>
    canManageCredential && !credential.from_enterprise && !credential.from_other_member
  return {
    apiKeySchema: schema.data ?? [],
    connectionActions: {
      onApiKeyReplaced: onUpdate,
      canManageConnection,
      canEditConnection: (credential) =>
        canManageConnection(credential) && !credential.not_allowed_to_use,
      remove: async (credential) => {
        await deleteCredential.mutateAsync({ params, body: { credential_id: credential.id } })
        toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
        onUpdate()
      },
      edit: {
        canEdit: canManageCredential,
        canUse: canUseCredential,
        resetSession: () => {
          pendingDefaultRenameRef.current = undefined
        },
        save: async ({ credential, name, setDefault }) => {
          await runWithCleanup(
            async () => {
              if (
                pendingDefaultRenameRef.current?.id !== credential.id ||
                pendingDefaultRenameRef.current.name !== name
              ) {
                await renameCredential.mutateAsync({
                  params,
                  body: { credential_id: credential.id, name },
                })
                pendingDefaultRenameRef.current = { id: credential.id, name }
              }
              if (setDefault) {
                await setDefaultCredential.mutateAsync({ params, body: { id: credential.id } })
              }
              pendingDefaultRenameRef.current = undefined
              toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
            },
            () => {
              // A rename can succeed even when setting the default connection fails.
              onUpdate()
            },
          )
        },
      },
    },
  }
}
