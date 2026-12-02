'use client'

import type { FC } from 'react'
import type { IconPickerValue } from '@/app/components/base/icon-picker'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import type { AppIconType } from '@/types/app'
import { zSsoProtocol } from '@dify/contracts/api/console/system-features/zod.gen'
import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Input } from '@langgenius/dify-ui/input'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { Switch } from '@langgenius/dify-ui/switch'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import {
  IconPicker,
  IconPickerContent,
  IconPickerIcon,
  IconPickerTrigger,
} from '@/app/components/base/icon-picker'
import { MCPAuthMethod } from '@/app/components/tools/types'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { shouldUseMcpIconForAppIcon } from '@/utils/mcp'
import { isValidServerID, isValidUrl, useMCPModalForm } from './hooks/use-mcp-modal-form'
import AuthenticationSection from './sections/authentication-section'
import ConfigurationsSection from './sections/configurations-section'
import HeadersSection from './sections/headers-section'

// SSO protocols whose token-endpoint flow supports refresh-token issuance and
// therefore can back MCP per-user identity forwarding. SAML cannot — it has
// no refresh model and no token endpoint, so the enterprise side returns the
// disabled stub for it.
type MCPModalConfirmPayload = {
  name: string
  server_url: string
  icon_type: AppIconType
  icon: string
  icon_background?: string
  server_identifier: string
  headers?: Record<string, string>
  is_dynamic_registration?: boolean
  authentication?: {
    client_id: string
    client_secret?: string
  }
  configuration: {
    timeout: number
    sse_read_timeout: number
  }
  identity_mode?: 'off' | 'idp_token'
}

type DuplicateAppModalProps = {
  data?: ToolWithProvider
  show: boolean
  onConfirm: (info: MCPModalConfirmPayload) => Promise<void> | void
  onHide: () => void
}

type MCPModalContentProps = {
  data?: ToolWithProvider
  onConfirm: (info: MCPModalConfirmPayload) => Promise<void> | void
  onHide: () => void
}

const MCPModalContent: FC<MCPModalContentProps> = ({ data, onConfirm, onHide }) => {
  const { t } = useTranslation(['common', 'tools'])
  const serverUrlInputId = useId()
  const nameInputId = useId()
  const serverIdentifierInputId = useId()
  const serverIdentifierDescriptionId = useId()

  const { isCreate, originalServerUrl, originalServerID, state, actions } = useMCPModalForm(data)

  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  // SAML has no refresh_token model, so the enterprise side can't mint
  // per-call MCP tokens. Only OIDC and OAuth2 can — gate the toggle on
  // both "SSO enforced" AND "protocol is refresh-capable".
  const ssoProtocol = systemFeatures.sso_enforced_for_signin_protocol
  const isForwardIdentitySupported =
    systemFeatures.sso_enforced_for_signin &&
    (ssoProtocol === zSsoProtocol.enum.oidc || ssoProtocol === zSsoProtocol.enum.oauth2)

  const authMethods = [
    {
      text: t(($) => $['mcp.modal.authentication'], { ns: 'tools' }),
      value: MCPAuthMethod.authentication,
    },
    { text: t(($) => $['mcp.modal.headers'], { ns: 'tools' }), value: MCPAuthMethod.headers },
    {
      text: t(($) => $['mcp.modal.configurations'], { ns: 'tools' }),
      value: MCPAuthMethod.configurations,
    },
  ]

  const submit = async () => {
    if (!isValidUrl(state.url)) {
      toast.error(t(($) => $['mcp.modal.invalidServerUrl'], { ns: 'tools' }))
      return
    }
    if (!isValidServerID(state.serverIdentifier.trim())) {
      toast.error(t(($) => $['mcp.modal.invalidServerIdentifier'], { ns: 'tools' }))
      return
    }
    const formattedHeaders = state.headers.reduce(
      (acc, item) => {
        if (item.key.trim()) acc[item.key.trim()] = item.value
        return acc
      },
      {} as Record<string, string>,
    )

    await onConfirm({
      server_url: originalServerUrl === state.url ? '[__HIDDEN__]' : state.url.trim(),
      name: state.name,
      icon_type: state.appIcon.type,
      icon: state.appIcon.type === 'emoji' ? state.appIcon.icon : state.appIcon.fileId,
      icon_background: state.appIcon.type === 'emoji' ? state.appIcon.background : undefined,
      server_identifier: state.serverIdentifier.trim(),
      headers: Object.keys(formattedHeaders).length > 0 ? formattedHeaders : undefined,
      is_dynamic_registration: state.isDynamicRegistration,
      authentication: {
        client_id: state.clientID,
        client_secret: state.credentials,
      },
      configuration: {
        timeout: state.timeout || 30,
        sse_read_timeout: state.sseReadTimeout || 300,
      },
      // Edit-mode data may carry idp_token; clamp to off when SSO is no
      // longer available so a stale row can't keep forwarding configured.
      identity_mode: state.forwardUserIdentity && isForwardIdentitySupported ? 'idp_token' : 'off',
    })
    if (isCreate) onHide()
  }

  const handleIconSelect = (payload: IconPickerValue) => {
    actions.setAppIcon(payload)
  }

  const isSubmitDisabled =
    !state.name || !state.url || !state.serverIdentifier || state.isFetchingIcon

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {!isCreate
            ? t(($) => $['mcp.modal.editTitle'], { ns: 'tools' })
            : t(($) => $['mcp.modal.title'], { ns: 'tools' })}
        </DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>

      <form
        className="contents"
        onSubmit={(event) => {
          event.preventDefault()
          if (isSubmitDisabled) return
          void submit()
        }}
      >
        <DialogBody className="space-y-5">
          {/* Server URL */}
          <div>
            <div className="mb-1 flex h-6 items-center">
              <label htmlFor={serverUrlInputId} className="system-sm-medium text-text-secondary">
                {t(($) => $['mcp.modal.serverUrl'], { ns: 'tools' })}
              </label>
            </div>
            <Input
              id={serverUrlInputId}
              value={state.url}
              onChange={(e) => actions.setUrl(e.target.value)}
              onBlur={(e) => actions.handleUrlBlur(e.target.value.trim())}
              placeholder={t(($) => $['mcp.modal.serverUrlPlaceholder'], { ns: 'tools' })}
            />
            {originalServerUrl && originalServerUrl !== state.url && (
              <div className="mt-1 flex h-5 items-center">
                <span className="body-xs-regular text-text-warning">
                  {t(($) => $['mcp.modal.serverUrlWarning'], { ns: 'tools' })}
                </span>
              </div>
            )}
          </div>

          {/* Name and Icon */}
          <div className="flex space-x-3">
            <div className="grow pb-1">
              <div className="mb-1 flex h-6 items-center">
                <label htmlFor={nameInputId} className="system-sm-medium text-text-secondary">
                  {t(($) => $['mcp.modal.name'], { ns: 'tools' })}
                </label>
              </div>
              <Input
                id={nameInputId}
                value={state.name}
                onChange={(e) => actions.setName(e.target.value)}
                placeholder={t(($) => $['mcp.modal.namePlaceholder'], { ns: 'tools' })}
              />
            </div>
            <div className="pt-2">
              <IconPicker value={state.appIcon} onValueChange={handleIconSelect}>
                <IconPickerTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $['mcp.modal.changeIcon'], { ns: 'tools' })}
                      className="group/edit-icon relative size-14 rounded-2xl p-0"
                    >
                      <>
                        {shouldUseMcpIconForAppIcon(
                          state.appIcon.type,
                          state.appIcon.type === 'emoji' ? state.appIcon.icon : '',
                        ) ? (
                          <Avatar
                            aria-hidden="true"
                            className="size-14 rounded-2xl border-[0.5px] border-divider-regular"
                          >
                            <AvatarFallback
                              className="text-text-primary-on-surface"
                              style={{
                                background:
                                  state.appIcon.type === 'emoji'
                                    ? state.appIcon.background || '#FFEAD5'
                                    : '#FFEAD5',
                              }}
                            >
                              <span className="i-custom-vender-other-mcp size-8" />
                            </AvatarFallback>
                          </Avatar>
                        ) : (
                          <IconPickerIcon size="xxl" />
                        )}
                        <span
                          aria-hidden="true"
                          className="pointer-events-none absolute inset-0 hidden items-center justify-center rounded-[inherit] bg-background-overlay-alt group-hover/edit-icon:flex group-focus-visible/edit-icon:flex"
                        >
                          <span className="i-ri-edit-line size-8 text-text-primary-on-surface" />
                        </span>
                      </>
                    </IconButton>
                  }
                />
                <IconPickerContent />
              </IconPicker>
            </div>
          </div>

          {/* Server Identifier */}
          <div>
            <div className="flex h-6 items-center">
              <label
                htmlFor={serverIdentifierInputId}
                className="system-sm-medium text-text-secondary"
              >
                {t(($) => $['mcp.modal.serverIdentifier'], { ns: 'tools' })}
              </label>
            </div>
            <div
              id={serverIdentifierDescriptionId}
              className="mb-1 body-xs-regular text-text-tertiary"
            >
              {t(($) => $['mcp.modal.serverIdentifierTip'], { ns: 'tools' })}
            </div>
            <Input
              id={serverIdentifierInputId}
              aria-describedby={serverIdentifierDescriptionId}
              value={state.serverIdentifier}
              onChange={(e) => actions.setServerIdentifier(e.target.value)}
              placeholder={t(($) => $['mcp.modal.serverIdentifierPlaceholder'], { ns: 'tools' })}
            />
            {originalServerID && originalServerID !== state.serverIdentifier && (
              <div className="mt-1 flex h-5 items-center">
                <span className="body-xs-regular text-text-warning">
                  {t(($) => $['mcp.modal.serverIdentifierWarning'], { ns: 'tools' })}
                </span>
              </div>
            )}
          </div>

          {isForwardIdentitySupported && (
            <div>
              <div className="mb-1 flex h-6 items-center">
                <Switch
                  className="me-2"
                  checked={state.forwardUserIdentity}
                  onCheckedChange={actions.setForwardUserIdentity}
                  aria-labelledby="mcp-forward-user-identity-label"
                />
                <span
                  id="mcp-forward-user-identity-label"
                  className="system-sm-medium text-text-secondary"
                >
                  {t(($) => $['mcp.modal.forwardUserIdentity'], { ns: 'tools' })}
                </span>
              </div>
              <div className="body-xs-regular text-text-tertiary">
                {t(($) => $['mcp.modal.forwardUserIdentityTip'], { ns: 'tools' })}
              </div>
            </div>
          )}

          {/* Auth Method Tabs */}
          <SegmentedControl<MCPAuthMethod>
            value={state.authMethod}
            onValueChange={actions.setAuthMethod}
            aria-label={t(($) => $['mcp.modal.authentication'], { ns: 'tools' })}
            className="w-full"
          >
            {authMethods.map((option) => (
              <SegmentedControlItem<MCPAuthMethod>
                key={option.value}
                value={option.value}
                className="flex-1"
              >
                {option.text}
              </SegmentedControlItem>
            ))}
          </SegmentedControl>

          {/* Tab Content */}
          {state.authMethod === MCPAuthMethod.authentication && (
            <AuthenticationSection
              isDynamicRegistration={state.isDynamicRegistration}
              onDynamicRegistrationChange={actions.setIsDynamicRegistration}
              clientID={state.clientID}
              onClientIDChange={actions.setClientID}
              credentials={state.credentials}
              onCredentialsChange={actions.setCredentials}
            />
          )}
          {state.authMethod === MCPAuthMethod.headers && (
            <HeadersSection
              headers={state.headers}
              onHeadersChange={actions.setHeaders}
              isCreate={isCreate}
            />
          )}
          {state.authMethod === MCPAuthMethod.configurations && (
            <ConfigurationsSection
              timeout={state.timeout}
              onTimeoutChange={actions.setTimeout}
              sseReadTimeout={state.sseReadTimeout}
              onSseReadTimeoutChange={actions.setSseReadTimeout}
            />
          )}
        </DialogBody>

        <DialogFooter>
          <Button onClick={onHide}>{t(($) => $['mcp.modal.cancel'], { ns: 'tools' })}</Button>
          <Button type="submit" disabled={isSubmitDisabled} variant="primary">
            {data
              ? t(($) => $['mcp.modal.save'], { ns: 'tools' })
              : t(($) => $['mcp.modal.confirm'], { ns: 'tools' })}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

/**
 * MCP Modal component for creating and editing MCP server configurations.
 *
 * Uses a keyed inner component to ensure form state resets when switching
 * between create mode and edit mode with different data.
 */
const MCPModal: FC<DuplicateAppModalProps> = ({ data, show, onConfirm, onHide }) => {
  // Use data ID as key to reset form state when switching between items
  const formKey = data?.id ?? 'create'

  return (
    <Dialog
      open={show}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
    >
      <DialogContent className="w-130">
        <MCPModalContent key={formKey} data={data} onConfirm={onConfirm} onHide={onHide} />
      </DialogContent>
    </Dialog>
  )
}

export default MCPModal
