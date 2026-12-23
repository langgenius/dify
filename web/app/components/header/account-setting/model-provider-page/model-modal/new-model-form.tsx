import type { NewModelPayload } from './handle'
import { zModelType } from '@dify/contracts/api/console/workspaces/zod.gen'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { useId } from 'react'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../atoms'
import { CredentialFields } from './credential-fields'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { credentialSubmission } from './submission'
import { CredentialSubmitError } from './submit-error'
import { useCredentialFields } from './use-credential-fields'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider.models

/** The model named in the submitted form. */
function readModel({ __model_name: model, __model_type }: Record<string, unknown>) {
  const { data: model_type } = zModelType.safeParse(__model_type)
  if (typeof model === 'string' && model && model_type) return { model, model_type }
}

export function NewModelForm({ payload }: { payload: NewModelPayload }) {
  const { provider } = payload
  const formId = useId()
  const { canCreateCredential } = useCredentialPermissions()
  const revealProviderModels = useRevealProviderModels()
  const creation = useMutation(credentials.post.mutationOptions(credentialSubmission))
  const fields = useCredentialFields(payload)

  return (
    <>
      <DialogBody>
        <CredentialFields
          {...fields}
          id={formId}
          onSubmit={(submitted) => {
            const model = readModel(submitted.credentials)
            if (creation.isPending || !canCreateCredential || !model) return
            creation.mutate(
              { params: { provider: provider.provider }, body: { ...submitted, ...model } },
              {
                onSuccess: () => {
                  revealProviderModels(provider)
                  modelCredentialDialog.close()
                },
              },
            )
          }}
        />
        <CredentialSubmitError error={creation.error} />
      </DialogBody>
      <CredentialFooter payload={payload} form={formId} disabled={!canCreateCredential} />
    </>
  )
}
