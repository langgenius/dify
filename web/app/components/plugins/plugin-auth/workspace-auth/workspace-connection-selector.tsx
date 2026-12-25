import type { usePluginAuth } from '../hooks/use-plugin-auth'
import type { Credential, PluginPayload } from '../types'
import type { CredentialPermission } from '@/models/permission'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { memo, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { openOAuthPopup } from '@/hooks/use-oauth'
import { PermissionLevel } from '@/models/permission'
import { consoleQuery } from '@/service/console'
import { OAuthClientSettingsDialogContent } from '../authorize/oauth-client-settings'
import OAuthVisibilityDialog from '../authorize/oauth-visibility-dialog'
import ConnectionSelector from '../connections/connection-selector'
import { useIsSavingOAuthClient } from '../hooks/use-credential-saving'
import { useOAuthClient } from '../hooks/use-oauth-client'
import { CredentialTypeEnum } from '../types'
import { useWorkspaceConnectionOperations } from './use-workspace-connection-operations'

export type WorkspaceConnectionSelectorProps = {
  variant?: 'card' | 'inline'
  warning?: boolean
  pluginPayload: PluginPayload
  authorization: ReturnType<typeof usePluginAuth>
  credentialId?: string
  useWorkspaceDefault?: boolean
  defaultVisibility?: CredentialPermission
  active?: boolean
  disabled?: boolean
  placeholder?: string
  removedPlaceholder?: string
  onClientTypeChange?: (type: 'default' | 'custom' | undefined) => void
  providerName?: string
  onAuthorizationItemClick: (id: string) => void
  onDefaultCredentialChange?: (id?: string) => void
}

const WorkspaceConnectionSelector = ({
  variant = 'card',
  warning,
  pluginPayload,
  authorization,
  credentialId,
  useWorkspaceDefault = true,
  defaultVisibility,
  active = true,
  disabled = false,
  placeholder,
  removedPlaceholder,
  onClientTypeChange,
  providerName,
  onAuthorizationItemClick,
  onDefaultCredentialChange,
}: WorkspaceConnectionSelectorProps) => {
  const { t } = useTranslation(['common', 'plugin', 'datasetSettings'])
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const {
    credentials,
    canApiKey,
    canOAuth,
    isLoading,
    notAllowCustomCredential,
    invalidPluginCredentialInfo,
  } = authorization
  const params = { provider: pluginPayload.provider }
  const operations = useWorkspaceConnectionOperations({
    pluginPayload,
    canApiKey:
      active &&
      (!!canApiKey ||
        credentials.some(
          (credential) => credential.credential_type === CredentialTypeEnum.API_KEY,
        )),
    onUpdate: () => void invalidPluginCredentialInfo(),
  })
  const oauthClient = useOAuthClient(pluginPayload, active && !!canOAuth)
  const oauthSchema = oauthClient.query
  const [oauthSettingsDialog] = useState(() => createDialogHandle())
  const isSavingOAuthClient = useIsSavingOAuthClient(pluginPayload)
  const [visibilityOpen, setVisibilityOpen] = useState(false)
  const [visibility, setVisibility] = useState<CredentialPermission>(
    defaultVisibility ?? PermissionLevel.onlyMe,
  )
  const oauthAuthorization = useMutation(
    consoleQuery.oauth.plugin.byProvider.tool.authorizationUrl.get.mutationOptions({
      onSuccess: ({ authorization_url }) => {
        if (!authorization_url) return
        let handled = false
        openOAuthPopup(authorization_url, (result) => {
          if (handled) return
          handled = true
          void Promise.resolve(invalidPluginCredentialInfo({ throwOnError: true }))
            .then(() => {
              if (result?.success && result.connectionId && canUseCredential)
                onAuthorizationItemClick(result.connectionId)
            })
            .catch(() => {})
        })
        setVisibilityOpen(false)
      },
    }),
  )

  const defaultCredential = credentials.find((credential) => credential.is_default)
  const selectedCredential = credentialId
    ? credentials.find((credential) => credential.id === credentialId)
    : useWorkspaceDefault
      ? defaultCredential
      : undefined
  const unavailable =
    selectedCredential?.not_allowed_to_use ||
    (!authorization.loadError &&
      !isLoading &&
      !selectedCredential &&
      (!!credentialId || useWorkspaceDefault))
  const selectedName =
    selectedCredential?.name ||
    (isLoading
      ? t(($) => $.loading, { ns: 'common' })
      : credentialId && !authorization.loadError
        ? (removedPlaceholder ?? t(($) => $['auth.authRemoved'], { ns: 'plugin' }))
        : (placeholder ?? t(($) => $['auth.workspaceDefault'], { ns: 'plugin' })))

  useEffect(() => {
    if (active && useWorkspaceDefault) onDefaultCredentialChange?.(defaultCredential?.id)
  }, [active, defaultCredential?.id, onDefaultCredentialChange, useWorkspaceDefault])

  const methodLabel = (credential?: Credential) =>
    credential?.credential_type === CredentialTypeEnum.OAUTH2
      ? t(($) => $['auth.connection.oauth'], { ns: 'plugin' })
      : t(($) => $['auth.connection.apiKey'], { ns: 'plugin' })
  const subtitle = (credential?: Credential) => {
    if (!credential) return t(($) => $['auth.unavailable'], { ns: 'plugin' })
    if (credential.not_allowed_to_use) return t(($) => $['auth.unavailable'], { ns: 'plugin' })
    if (credential.credential_type === CredentialTypeEnum.API_KEY) {
      for (const field of operations.apiKeySchema) {
        if (field.type !== FormTypeEnum.secretInput) continue
        const value = credential.credentials?.[field.name]
        // Only show a schema-identified, already-masked value; never reveal raw credentials.
        const masked = typeof value === 'string' && value.match(/^[^*•]{0,2}[*•]+([^*•]{0,4})$/)
        if (masked) return `••••${masked[1] ? ` ${masked[1]}` : ''}`
      }
    }
    return methodLabel(credential)
  }
  const openOAuthSettings = () => {
    if (!canManageCredential || notAllowCustomCredential) return
    oauthSettingsDialog.open(null)
  }
  const startOAuth = () => {
    if (!canManageCredential || notAllowCustomCredential || oauthSchema.isPending) return
    if (
      oauthSchema.data?.is_system_oauth_params_exists ||
      oauthSchema.data?.is_oauth_custom_client_enabled
    ) {
      setVisibility(defaultVisibility ?? PermissionLevel.onlyMe)
      setVisibilityOpen(true)
    } else {
      openOAuthSettings()
    }
  }

  return (
    <>
      <ConnectionSelector
        dataSource={{
          variant,
          warning,
          credentials,
          selectedCredential,
          workspaceDefault: useWorkspaceDefault
            ? {
                option: {
                  id: '__workspace_default__',
                  name: t(($) => $['auth.workspaceDefault'], { ns: 'plugin' }),
                  subtitle:
                    defaultCredential?.name ?? t(($) => $['auth.unavailable'], { ns: 'plugin' }),
                  disabled:
                    !canUseCredential || !defaultCredential || defaultCredential.not_allowed_to_use,
                },
                selected: !credentialId,
                select: () =>
                  onAuthorizationItemClick(
                    onDefaultCredentialChange ? (defaultCredential?.id ?? '') : '',
                  ),
              }
            : undefined,
          fallbackName: selectedName,
          unavailable,
          disabled: disabled || !active,
          loadError: authorization.loadError,
          canUse: canUseCredential,
          canCreate: canCreateCredential,
          canOAuth: !!canOAuth,
          canApiKey: !!canApiKey,
          allowCustom: !notAllowCustomCredential,
          oauthDisabled: !canManageCredential || oauthSchema.isPending || oauthSchema.isError,
          pluginPayload,
          emptyState: 'picker',
          defaultVisibility,
          connectionActions: operations.connectionActions,
          providerName,
          subtitle,
          select: (credential) => {
            if (!canUseCredential) return
            onAuthorizationItemClick(credential.id)
          },
          onCreated: async (id) => {
            try {
              await invalidPluginCredentialInfo({ throwOnError: true })
            } catch {
              // Creation succeeded. Keep the selection and let the list show its refresh error.
              return
            }
            if (id && canUseCredential) onAuthorizationItemClick(id)
          },
          addOAuth: startOAuth,
          openOAuthClientSettings: openOAuthSettings,
        }}
      />
      <Dialog
        handle={oauthSettingsDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isSavingOAuthClient && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        <OAuthClientSettingsDialogContent
          onClose={() => oauthSettingsDialog.close()}
          pluginPayload={pluginPayload}
          schemas={oauthClient.schemas}
          redirectUri={oauthClient.redirectUri}
          disabled={!canManageCredential || oauthSchema.isPending}
          editValues={oauthClient.editValues}
          hasOriginalClientParams={oauthClient.hasOriginalClientParams}
          onUpdate={() => {
            invalidPluginCredentialInfo()
            oauthSchema.refetch().catch(() => {})
          }}
          onClientTypeChange={onClientTypeChange}
          onRequestAuthorization={() => {
            setVisibility(defaultVisibility ?? PermissionLevel.onlyMe)
            setVisibilityOpen(true)
          }}
        />
      </Dialog>
      <OAuthVisibilityDialog
        open={visibilityOpen}
        onOpenChange={setVisibilityOpen}
        permission={visibility}
        onPermissionChange={setVisibility}
        loading={oauthAuthorization.isPending}
        onConfirm={() => {
          if (!canManageCredential || oauthAuthorization.isPending) return
          oauthAuthorization.mutate({ params, query: { visibility } })
        }}
      />
    </>
  )
}

export default memo(WorkspaceConnectionSelector)
