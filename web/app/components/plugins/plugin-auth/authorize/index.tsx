import type { ReactElement } from 'react'
import type { PluginPayload } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import AddApiKeyButton from './add-api-key-button'
import AddOAuthButton from './add-oauth-button'

type AuthorizeProps = {
  pluginPayload: PluginPayload
  /** Label for the single-method authorization action. */
  buttonText?: string
  theme?: 'primary' | 'secondary'
  showDivider?: boolean
  canOAuth?: boolean
  canApiKey?: boolean
  onUpdate?: () => void
  notAllowCustomCredential?: boolean
  /** Opens the owner's API key dialog, for an owner such as a popover that closes itself first. */
  onApiKeyClick?: () => void
}

const Authorize = ({
  pluginPayload,
  buttonText,
  theme = 'primary',
  showDivider = true,
  canOAuth,
  canApiKey,
  onUpdate,
  notAllowCustomCredential,
  onApiKeyClick,
}: AuthorizeProps) => {
  const { t } = useTranslation(['plugin'])
  const { canCreateCredential } = useCredentialPermissions()
  const disabled = !canCreateCredential || notAllowCustomCredential
  const apiKeyButtonText = canOAuth
    ? t(($) => $['auth.common.addApiKey'], { ns: 'plugin' })
    : (buttonText ?? t(($) => $['auth.useApiAuth'], { ns: 'plugin' }))
  const apiKeyButtonVariant =
    theme === 'secondary' ? 'secondary' : canOAuth ? 'secondary-accent' : 'primary'

  return (
    <div className="flex items-center space-x-1.5">
      {canOAuth && (
        <AuthorizationMethod unavailable={notAllowCustomCredential}>
          <AddOAuthButton
            pluginPayload={pluginPayload}
            buttonText={
              canApiKey
                ? t(($) => $['auth.addOAuth'], { ns: 'plugin' })
                : (buttonText ?? t(($) => $['auth.useOAuthAuth'], { ns: 'plugin' }))
            }
            {...(theme === 'secondary' && {
              buttonVariant: 'secondary',
              className: 'hover:bg-components-button-secondary-bg',
              buttonLeftClassName: 'hover:bg-components-button-secondary-bg-hover',
              buttonRightClassName: 'hover:bg-components-button-secondary-bg-hover',
              dividerClassName: 'bg-divider-regular opacity-100',
            })}
            disabled={disabled}
            onUpdate={onUpdate}
          />
        </AuthorizationMethod>
      )}
      {showDivider && canOAuth && canApiKey && (
        <div className="flex shrink-0 flex-col items-center justify-between system-2xs-medium-uppercase text-text-tertiary">
          <div className="h-2 w-px bg-divider-subtle"></div>
          or
          <div className="h-2 w-px bg-divider-subtle"></div>
        </div>
      )}
      {canApiKey && (
        <AuthorizationMethod unavailable={notAllowCustomCredential}>
          {onApiKeyClick ? (
            <Button
              className="w-full"
              variant={apiKeyButtonVariant}
              disabled={disabled}
              onClick={onApiKeyClick}
            >
              {apiKeyButtonText}
            </Button>
          ) : (
            <AddApiKeyButton
              pluginPayload={pluginPayload}
              buttonVariant={apiKeyButtonVariant}
              buttonText={apiKeyButtonText}
              disabled={disabled}
              onUpdate={onUpdate}
            />
          )}
        </AuthorizationMethod>
      )}
    </div>
  )
}

function AuthorizationMethod({
  unavailable,
  children,
}: {
  unavailable?: boolean
  children: ReactElement
}) {
  const { t } = useTranslation(['plugin'])
  if (!unavailable) return <div className="min-w-0 flex-1">{children}</div>

  return (
    <Tooltip>
      <TooltipTrigger render={<div className="min-w-0 flex-1 opacity-50" />}>
        {children}
      </TooltipTrigger>
      <TooltipContent>{t(($) => $['auth.credentialUnavailable'], { ns: 'plugin' })}</TooltipContent>
    </Tooltip>
  )
}

export default Authorize
