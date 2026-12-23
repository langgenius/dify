import type { CredentialDialogPayload } from './handle'
import { ModelModalModeEnum } from '../declarations'
import { AddModelForm } from './add-model-form'
import { ModelCredentialForm } from './model-credential-form'
import { ProviderCredentialForm } from './provider-credential-form'

export default function CredentialForm(payload: CredentialDialogPayload) {
  const { isModelCredential, mode, model } = payload

  if (!isModelCredential) return <ProviderCredentialForm {...payload} />
  if (mode === ModelModalModeEnum.addCustomModelToModelList && model)
    return <AddModelForm {...payload} model={model} />
  return <ModelCredentialForm {...payload} />
}
