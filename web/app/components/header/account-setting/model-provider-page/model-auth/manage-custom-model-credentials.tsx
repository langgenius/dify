import { Button } from '@langgenius/dify-ui/button'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLazyModelProviderDetail } from '../hooks'
import { preloadModelCredentialDialog } from '../model-modal/handle'
import {
  CredentialMenu,
  CredentialMenuContent,
  CredentialMenuList,
  CredentialMenuTitle,
} from './credential-menu'
import { CredentialGroup } from './credential-menu/credential-group'
import { getCustomModels } from './hooks/get-custom-models'

/** Loads the provider when pressed, then lists the credentials of its custom models. */
export default function ManageCustomModelCredentials({ providerName }: { providerName: string }) {
  const { t } = useTranslation(['modelProvider'])
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  // Nothing here can be chosen, so focus starts on the titled menu instead of an unnamed action.
  const contentRef = useRef<HTMLDivElement>(null)
  const {
    providerDetail: provider,
    loadProviderDetail,
    isLoadingProviderDetail,
  } = useLazyModelProviderDetail(providerName)
  const customModels = provider ? getCustomModels(provider) : []
  const handleOpenChange = async (open: boolean) => {
    if (!open || provider || (await loadProviderDetail())) setIsMenuOpen(open)
  }

  if (provider && !customModels.length) return null

  return (
    <CredentialMenu open={isMenuOpen} onOpenChange={(open) => void handleOpenChange(open)}>
      <PopoverTrigger
        onPointerEnter={preloadModelCredentialDialog}
        onFocus={preloadModelCredentialDialog}
        render={
          <Button
            variant="ghost"
            size="sm"
            loading={!provider && isLoadingProviderDetail}
            className="me-0.5 text-text-tertiary data-popup-open:bg-components-button-ghost-bg-hover"
          />
        }
      >
        {t(($) => $['modelProvider.auth.manageCredentials'], { ns: 'modelProvider' })}
      </PopoverTrigger>
      {provider && (
        <CredentialMenuContent ref={contentRef} initialFocus={contentRef}>
          <CredentialMenuTitle>
            {t(($) => $['modelProvider.auth.customModelCredentials'], { ns: 'modelProvider' })}
          </CredentialMenuTitle>
          <CredentialMenuList>
            {customModels.map((model) => (
              <CredentialGroup
                key={`${model.model_type}/${model.model}`}
                provider={provider}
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
      )}
    </CredentialMenu>
  )
}
