import type { Credential, ModelProvider, PreferredProviderTypeEnum } from '../../declarations'
import type { CredentialPanelState } from '../use-credential-panel-state'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { useMutation } from '@tanstack/react-query'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useRefreshModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { ConfigurationMethodEnum } from '../../declarations'
import { modelCredentialDialog } from '../../model-modal/handle'
import { modelProviderWrite } from '../../write-options'
import ApiKeySection from './api-key-section'
import CreditsExhaustedAlert from './credits-exhausted-alert'
import CreditsFallbackAlert from './credits-fallback-alert'
import UsagePrioritySection from './usage-priority-section'
import { useActivateCredential } from './use-activate-credential'

const EMPTY_CREDENTIALS: Credential[] = []

type DropdownContentProps = {
  provider: ModelProvider
  state: CredentialPanelState
  isChangingPriority: boolean
  onChangePriority: (key: PreferredProviderTypeEnum) => void
  onClose: () => void
}

function DropdownContent({
  provider,
  state,
  isChangingPriority,
  onChangePriority,
  onClose,
}: DropdownContentProps) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const { available_credentials } = provider.custom_configuration
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()

  const { handleRefreshModel } = useRefreshModel()
  const [deleteDialog] = useState(() => createAlertDialogHandle<Credential>())
  const deletion = useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.credentials.delete.mutationOptions({
      ...modelProviderWrite,
      onSuccess: () => handleRefreshModel(provider, undefined, true),
    }),
  )

  const { selectedCredentialId, isActivating, activate } = useActivateCredential(provider)

  const handleEdit = useCallback(
    (credential?: Credential) => {
      if (credential ? !canManageCredential : !canCreateCredential) return

      modelCredentialDialog.openWithPayload({
        provider,
        configurateMethod: ConfigurationMethodEnum.predefinedModel,
        credential,
      })
      onClose()
    },
    [canCreateCredential, canManageCredential, onClose, provider],
  )

  const handleDelete = useCallback(
    (credential?: Credential) => {
      if (canManageCredential && credential) deleteDialog.openWithPayload(credential)
    },
    [canManageCredential, deleteDialog],
  )

  const handleAdd = useCallback(() => {
    if (!canCreateCredential) return

    modelCredentialDialog.openWithPayload({
      provider,
      configurateMethod: ConfigurationMethodEnum.predefinedModel,
    })
    onClose()
  }, [canCreateCredential, onClose, provider])

  const showCreditsExhaustedAlert = state.isCreditsExhausted && state.supportsCredits
  const hasApiKeyFallback =
    state.variant === 'api-fallback' ||
    (state.variant === 'api-active' && state.priority === 'apiKey')
  const showCreditsFallbackAlert =
    state.priority === 'apiKey' &&
    state.supportsCredits &&
    !state.isCreditsExhausted &&
    state.variant !== 'api-active'

  return (
    <>
      <div className="w-[320px]">
        {state.showPrioritySwitcher && (
          <UsagePrioritySection
            value={state.priority}
            disabled={isChangingPriority || !canUseCredential}
            onSelect={onChangePriority}
          />
        )}
        {showCreditsFallbackAlert && <CreditsFallbackAlert hasCredentials={state.hasCredentials} />}
        {showCreditsExhaustedAlert && (
          <CreditsExhaustedAlert hasApiKeyFallback={hasApiKeyFallback} />
        )}
        <ApiKeySection
          provider={provider}
          credentials={available_credentials ?? EMPTY_CREDENTIALS}
          selectedCredentialId={selectedCredentialId}
          isActivating={isActivating}
          onItemClick={activate}
          onEdit={handleEdit}
          onDelete={handleDelete}
          onAdd={handleAdd}
        />
      </div>
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && deletion.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload: credential }) => (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['modelProvider.confirmDelete'], { ns: 'modelProvider' })}
              </AlertDialogTitle>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton disabled={deletion.isPending}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                loading={deletion.isPending}
                onClick={() => {
                  if (!credential) return
                  deletion.mutate(
                    {
                      params: { provider: provider.provider },
                      body: { credential_id: credential.credential_id },
                    },
                    { onSuccess: () => deleteDialog.close() },
                  )
                }}
              >
                {t(($) => $['operation.delete'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}

export default memo(DropdownContent)
