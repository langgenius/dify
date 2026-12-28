import type { Credential, CustomModel, ModelProvider } from '../declarations'
import type { CredentialSaved } from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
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

type SwitchCredentialInLoadBalancingProps = {
  provider: ModelProvider
  model: CustomModel
  credentials?: Credential[]
  customModelCredential?: Credential
  setCustomModelCredential: (credential: Credential) => void
  onUpdate?: CredentialSaved
  onRemove?: (credentialId: string) => void
}

export default function SwitchCredentialInLoadBalancing({
  provider,
  model,
  customModelCredential,
  setCustomModelCredential,
  credentials: availableCredentials,
  onUpdate,
  onRemove,
}: SwitchCredentialInLoadBalancingProps) {
  const { t } = useTranslation(['modelProvider', 'plugin'])
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const credentials = availableCredentials ?? []
  const isEmpty = !credentials.length
  const canCreate = canCreateCredential && provider.allow_custom_token !== false
  const selectedCredentialId = customModelCredential?.credential_id
  const currentCredential = credentials.find((c) => c.credential_id === selectedCredentialId)
  const isRemoved = !isEmpty && !!selectedCredentialId && !currentCredential
  const isUnavailable = !!currentCredential?.not_allowed_to_use
  const isBlocked =
    (isEmpty && !canCreate) || (!canUseCredential && !canCreateCredential && !canManageCredential)

  return (
    <CredentialMenu onSave={onUpdate} onRemove={onRemove}>
      <Tooltip disabled={!isBlocked}>
        <TooltipTrigger
          render={
            <PopoverTrigger
              onClick={(event) => {
                if (!isEmpty) return
                event.preventBaseUIHandler()
                openModelSettingsCredential({ provider, model, onSave: onUpdate })
              }}
              onPointerEnter={preloadModelCredentialDialog}
              onFocus={preloadModelCredentialDialog}
              render={
                <Button
                  variant="secondary"
                  disabled={isBlocked}
                  focusableWhenDisabled
                  className={cn(
                    'shrink-0',
                    (isRemoved || isUnavailable) &&
                      'text-components-button-destructive-secondary-text',
                  )}
                />
              }
            />
          }
        >
          {!isEmpty && selectedCredentialId && (
            <StatusDot status={isRemoved || isUnavailable ? 'error' : 'success'} />
          )}
          {isRemoved
            ? t(($) => $['modelProvider.auth.authRemoved'], { ns: 'modelProvider' })
            : isUnavailable || (isEmpty && !canCreate)
              ? t(($) => $['auth.credentialUnavailableInButton'], { ns: 'plugin' })
              : isEmpty
                ? t(($) => $['modelProvider.auth.addCredential'], { ns: 'modelProvider' })
                : customModelCredential?.credential_name ||
                  t(($) => $['modelProvider.auth.modelCredentials'], { ns: 'modelProvider' })}
          {currentCredential?.from_enterprise && <Badge>Enterprise</Badge>}
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4" />
        </TooltipTrigger>
        <TooltipContent>
          {t(($) => $['auth.credentialUnavailable'], { ns: 'plugin' })}
        </TooltipContent>
      </Tooltip>
      <CredentialMenuContent>
        <CredentialMenuTitle>
          {t(($) => $['modelProvider.auth.modelCredentials'], { ns: 'modelProvider' })}
        </CredentialMenuTitle>
        <CredentialMenuList>
          <CredentialGroup
            provider={provider}
            model={model}
            credentials={credentials}
            selectedCredentialId={selectedCredentialId ?? null}
            onSelect={setCustomModelCredential}
          />
        </CredentialMenuList>
        <CredentialMenuAddButton provider={provider} model={model} />
      </CredentialMenuContent>
    </CredentialMenu>
  )
}
