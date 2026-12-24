import type { Credential, ModelProvider } from '../../declarations'
import { Button } from '@langgenius/dify-ui/button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import CredentialItem from '../../model-auth/credential-menu/credential-item'

type ApiKeySectionProps = {
  provider: ModelProvider
  credentials: Credential[]
  selectedCredentialId: string | undefined
  isActivating?: boolean
  onItemClick: (credential: Credential) => void
  onEdit: (credential: Credential) => void
  onDelete: (credential: Credential) => void
  onAdd: () => void
}

function ApiKeySection({
  provider,
  credentials,
  selectedCredentialId,
  isActivating,
  onItemClick,
  onEdit,
  onDelete,
  onAdd,
}: ApiKeySectionProps) {
  const { t } = useTranslation(['modelProvider'])
  const notAllowCustomCredential = provider.allow_custom_token === false
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()

  if (!credentials.length) {
    return (
      <div className="flex flex-col gap-2 p-2">
        <div className="rounded-[10px] bg-linear-to-r from-state-base-hover to-transparent p-4">
          <div className="flex flex-col gap-1">
            <div className="system-sm-medium text-text-secondary">
              {t(($) => $['modelProvider.card.noApiKeysTitle'], { ns: 'modelProvider' })}
            </div>
            <div className="system-xs-regular text-text-tertiary">
              {t(($) => $['modelProvider.card.noApiKeysDescription'], { ns: 'modelProvider' })}
            </div>
          </div>
        </div>
        {!notAllowCustomCredential && canCreateCredential && (
          <Button onClick={onAdd} className="w-full">
            {t(($) => $['modelProvider.auth.addApiKey'], { ns: 'modelProvider' })}
          </Button>
        )}
      </div>
    )
  }

  return (
    <div className="border-t border-t-divider-subtle">
      <div className="px-1">
        <div className="ps-7 pe-2 pt-3 pb-1 system-xs-medium-uppercase text-text-tertiary">
          {t(($) => $['modelProvider.auth.apiKeys'], { ns: 'modelProvider' })}
        </div>
        <div className="max-h-50 overflow-y-auto">
          {credentials.map((credential) => (
            <CredentialItem
              key={credential.credential_id}
              credential={credential}
              disabled={isActivating}
              isSelected={credential.credential_id === selectedCredentialId}
              onSelect={canUseCredential ? () => onItemClick(credential) : undefined}
              onEdit={canManageCredential ? () => onEdit(credential) : undefined}
              onDelete={canManageCredential ? () => onDelete(credential) : undefined}
            />
          ))}
        </div>
      </div>
      {!notAllowCustomCredential && canCreateCredential && (
        <div className="p-2">
          <Button onClick={onAdd} className="w-full">
            {t(($) => $['modelProvider.auth.addApiKey'], { ns: 'modelProvider' })}
          </Button>
        </div>
      )}
    </div>
  )
}

export default memo(ApiKeySection)
