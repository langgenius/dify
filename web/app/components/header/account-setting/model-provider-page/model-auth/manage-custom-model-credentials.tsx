import type { PopoverProps } from '@langgenius/dify-ui/popover'
import type { ModelProvider } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { preloadModelCredentialDialog } from '../model-modal/handle'
import {
  CredentialMenu,
  CredentialMenuContent,
  CredentialMenuList,
  CredentialMenuTitle,
} from './credential-menu'
import { CredentialGroup } from './credential-menu/credential-group'
import { getCustomModels } from './hooks/get-custom-models'

type ManageCustomModelCredentialsProps = Pick<PopoverProps, 'open' | 'onOpenChange'> & {
  provider: ModelProvider
}

export default function ManageCustomModelCredentials({
  provider,
  open,
  onOpenChange,
}: ManageCustomModelCredentialsProps) {
  const { t } = useTranslation(['modelProvider'])
  // Nothing here can be chosen, so focus starts on the titled menu instead of an unnamed action.
  const contentRef = useRef<HTMLDivElement>(null)
  const customModels = getCustomModels(provider)

  if (!customModels.length) return null

  return (
    <CredentialMenu provider={provider} open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger
        onPointerEnter={preloadModelCredentialDialog}
        onFocus={preloadModelCredentialDialog}
        render={
          <Button
            variant="ghost"
            size="sm"
            className="me-0.5 text-text-tertiary data-popup-open:bg-components-button-ghost-bg-hover"
          />
        }
      >
        {t(($) => $['modelProvider.auth.manageCredentials'], { ns: 'modelProvider' })}
      </PopoverTrigger>
      <CredentialMenuContent ref={contentRef} initialFocus={contentRef}>
        <CredentialMenuTitle>
          {t(($) => $['modelProvider.auth.customModelCredentials'], { ns: 'modelProvider' })}
        </CredentialMenuTitle>
        <CredentialMenuList>
          {customModels.map((model) => (
            <CredentialGroup
              key={`${model.model_type}/${model.model}`}
              model={model}
              title={model.model}
              credentials={model.available_model_credentials ?? []}
              inUse={{
                credentialId: model.current_credential_id,
                reason: t(($) => $['modelProvider.auth.customModelCredentialsDeleteTip'], {
                  ns: 'modelProvider',
                }),
              }}
            />
          ))}
        </CredentialMenuList>
      </CredentialMenuContent>
    </CredentialMenu>
  )
}
