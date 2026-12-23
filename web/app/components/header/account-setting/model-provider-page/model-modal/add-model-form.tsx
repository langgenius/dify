import type { Credential, CustomModel } from '../declarations'
import type { CredentialDialogPayload } from './handle'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRefreshModel } from '../hooks'
import CredentialSelector from '../model-auth/credential-selector'
import { CredentialFields } from './credential-fields'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { CredentialSelectorSkeleton } from './loading'
import { credentialSubmission } from './submission'
import { useCreateModelCredential } from './use-create-model-credential'
import { useCredentialFields } from './use-credential-fields'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider.models

type AddModelFormProps = CredentialDialogPayload & { model: CustomModel }

/** Adds a known model to the model list with one of its credentials or a new one. */
export function AddModelForm(payload: AddModelFormProps) {
  const { provider, mode } = payload
  const params = { provider: provider.provider }
  const model = { model: payload.model.model, model_type: payload.model.model_type }
  const { t } = useTranslation(['common', 'modelProvider'])
  const formId = useId()
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const { handleRefreshModel } = useRefreshModel()
  const [selected, setSelected] = useState<Credential & { addNewCredential?: boolean }>()
  const { data: saved, isLoading } = useQuery(
    credentials.get.queryOptions({
      input: { params, query: { ...model, config_from: 'custom-model' } },
    }),
  )
  const activation = useMutation(
    credentials.switch.post.mutationOptions({
      ...credentialSubmission,
      onSuccess: () => {
        toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
        handleRefreshModel(provider, undefined, true)
      },
    }),
  )
  const creation = useCreateModelCredential(payload)
  const isPending = activation.isPending || creation.isPending
  const isAddingCredential = !!selected?.addNewCredential
  const fields = useCredentialFields(payload)
  const closeOnSuccess = { onSuccess: () => modelCredentialDialog.close() }

  return (
    <>
      <DialogBody>
        {isLoading ? (
          <CredentialSelectorSkeleton />
        ) : (
          <CredentialSelector
            credentials={saved?.available_credentials ?? []}
            onSelect={setSelected}
            selectedCredential={selected}
            disabled={isPending}
            notAllowAddNewCredential={provider.allow_custom_token === false || !canCreateCredential}
          />
        )}
        {isAddingCredential && (
          <>
            <div className="mt-6 mb-3 flex items-center system-xs-medium-uppercase text-text-tertiary">
              {t(($) => $['modelProvider.auth.modelCredential'], { ns: 'modelProvider' })}
              <div className="ms-2 h-px grow bg-linear-to-r from-divider-regular to-background-gradient-mask-transparent rtl:bg-linear-to-l" />
            </div>
            <CredentialFields
              {...fields}
              id={formId}
              disabled={isPending}
              onSubmit={(body) => {
                if (isPending || !canCreateCredential) return
                creation.mutate({ params, body: { ...body, ...model } }, closeOnSuccess)
              }}
            />
          </>
        )}
      </DialogBody>
      {isAddingCredential ? (
        <CredentialFooter
          provider={provider}
          mode={mode}
          isPending={isPending}
          type="submit"
          form={formId}
          disabled={!canCreateCredential}
        />
      ) : (
        <CredentialFooter
          provider={provider}
          mode={mode}
          isPending={isPending}
          disabled={!selected || !canUseCredential}
          onClick={() => {
            if (!selected) return
            activation.mutate(
              { params, body: { ...model, credential_id: selected.credential_id } },
              closeOnSuccess,
            )
          }}
        />
      )}
    </>
  )
}
