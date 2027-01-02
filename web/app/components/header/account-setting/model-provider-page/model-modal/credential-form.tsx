import type { CredentialDialogPayload } from './handle'
import { KnownModelForm } from './known-model-form'
import { ModelCredentialForm } from './model-credential-form'
import { NewModelForm } from './new-model-form'
import { ProviderCredentialForm } from './provider-credential-form'

export default function CredentialForm({ payload }: { payload: CredentialDialogPayload }) {
  switch (payload.type) {
    case 'provider-credential':
      return <ProviderCredentialForm payload={payload} />
    case 'model-credential':
      return <ModelCredentialForm payload={payload} />
    case 'new-model':
      return <NewModelForm payload={payload} />
    case 'known-model':
      return <KnownModelForm payload={payload} />
  }
}
