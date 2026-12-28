import type {
  Credential,
  CustomModelCredential,
  ModelCredential,
  ModelProvider,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { CredentialSaved } from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import { ConfigurationMethodEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { openModelSettingsCredential, preloadModelCredentialDialog } from '../model-modal/handle'
import {
  CredentialMenu,
  CredentialMenuAddButton,
  CredentialMenuContent,
  CredentialMenuList,
  CredentialMenuTitle,
} from './credential-menu'
import { CredentialGroup } from './credential-menu/credential-group'

type AddCredentialInLoadBalancingProps = {
  provider: ModelProvider
  model: CustomModelCredential
  configurationMethod: ConfigurationMethodEnum
  modelCredential: ModelCredential
  onSelectCredential: (credential: Credential) => void
  onUpdate?: CredentialSaved
  onRemove?: (credentialId: string) => void
}

export default function AddCredentialInLoadBalancing({
  provider,
  model,
  configurationMethod,
  modelCredential,
  onSelectCredential,
  onUpdate,
  onRemove,
}: AddCredentialInLoadBalancingProps) {
  const { t } = useTranslation(['modelProvider'])
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const credentials = modelCredential.available_credentials ?? []
  const customModel =
    configurationMethod === ConfigurationMethodEnum.customizableModel ? model : undefined
  const createsDirectly =
    !credentials.length && canCreateCredential && provider.allow_custom_token !== false

  if (!canUseCredential && !canCreateCredential && !(canManageCredential && credentials.length))
    return null

  return (
    <CredentialMenu onSave={onUpdate} onRemove={onRemove}>
      <PopoverTrigger
        className="flex h-8 items-center rounded-lg px-3 system-sm-medium text-text-accent hover:bg-state-base-hover data-popup-open:bg-state-base-hover"
        onClick={(event) => {
          if (!createsDirectly) return
          event.preventBaseUIHandler()
          openModelSettingsCredential({ provider, model: customModel, onSave: onUpdate })
        }}
        onPointerEnter={preloadModelCredentialDialog}
        onFocus={preloadModelCredentialDialog}
      >
        <span aria-hidden="true" className="me-2 i-ri-add-line size-4" />
        {t(($) => $['modelProvider.auth.addCredential'], { ns: 'modelProvider' })}
      </PopoverTrigger>
      <CredentialMenuContent
        align="start"
        aria-label={
          customModel
            ? undefined
            : t(($) => $['modelProvider.auth.apiKeys'], { ns: 'modelProvider' })
        }
      >
        {customModel && (
          <CredentialMenuTitle>
            {t(($) => $['modelProvider.auth.modelCredentials'], { ns: 'modelProvider' })}
          </CredentialMenuTitle>
        )}
        <CredentialMenuList>
          <CredentialGroup
            provider={provider}
            model={customModel}
            title={
              customModel
                ? undefined
                : t(($) => $['modelProvider.auth.apiKeys'], { ns: 'modelProvider' })
            }
            credentials={credentials}
            onSelect={onSelectCredential}
          />
        </CredentialMenuList>
        <CredentialMenuAddButton provider={provider} model={customModel} />
      </CredentialMenuContent>
    </CredentialMenu>
  )
}
