import type { Credential, CustomModel, ModelProvider } from '../../declarations'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import ModelIcon from '../../model-icon'
import { useCredentialMenu } from './context'
import CredentialItem from './credential-item'

type CredentialGroupProps = {
  provider: ModelProvider
  /** The custom model the credentials belong to. Without one they are the provider's own. */
  model?: CustomModel
  title?: string
  credentials: Credential[]
  /** Marks the current choice, or none with `null`. Leave it out when the list marks no choice. */
  selectedCredentialId?: string | null
  onSelect?: (credential: Credential) => void
  /** Keeps the credential in use from being deleted, and says why. */
  inUse?: { credentialId?: string; reason: string }
}

/** Credentials that share an owner, with the actions the user may take on them. */
export function CredentialGroup({
  provider,
  model,
  title,
  credentials,
  selectedCredentialId,
  onSelect,
  inUse,
}: CredentialGroupProps) {
  const { close, openForm, confirmDelete } = useCredentialMenu()
  const { canUseCredential, canManageCredential } = useCredentialPermissions()

  return (
    <div className="p-1">
      {title && (
        <div className="flex h-9 items-center px-2">
          {model && (
            <ModelIcon
              className="me-1 size-5 shrink-0"
              provider={provider}
              modelName={model.model}
            />
          )}
          <div className="mx-1 grow truncate system-md-medium text-text-primary" title={title}>
            {title}
          </div>
        </div>
      )}
      {credentials.map((credential) => (
        <CredentialItem
          key={credential.credential_id}
          credential={credential}
          isSelected={
            selectedCredentialId === undefined
              ? undefined
              : selectedCredentialId === credential.credential_id
          }
          onSelect={
            onSelect && canUseCredential
              ? () => {
                  onSelect(credential)
                  close()
                }
              : undefined
          }
          onEdit={canManageCredential ? () => openForm({ provider, credential, model }) : undefined}
          onDelete={
            canManageCredential ? () => confirmDelete({ provider, credential, model }) : undefined
          }
          deleteDisabledReason={
            inUse?.credentialId === credential.credential_id ? inUse.reason : undefined
          }
        />
      ))}
    </div>
  )
}
