import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { PluginPayload } from '../types'
import type { FormSchema } from '@/app/components/base/form/types'
import type { CredentialPermission } from '@/models/permission'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { LoadError } from '@/app/components/base/load-error'
import { openOAuthPopup } from '@/hooks/use-oauth'
import { PermissionLevel } from '@/models/permission'
import { pluginOAuthClientSchemaQueryOptions } from '@/service/plugin-credential-queries'
import { useGetPluginOAuthUrlHook } from '../hooks/use-credential'
import { useIsSavingOAuthClient } from '../hooks/use-credential-saving'
import { AuthCategory } from '../types'
import { OAuthClientSettingsDialogContent } from './oauth-client-settings'
import OAuthVisibilityDialog from './oauth-visibility-dialog'

export type AddOAuthButtonProps = {
  pluginPayload: PluginPayload
  buttonVariant?: NonNullable<ButtonProps['variant']>
  buttonText?: string
  className?: string
  buttonLeftClassName?: string
  buttonRightClassName?: string
  dividerClassName?: string
  disabled?: boolean
  onUpdate?: () => void
  renderTrigger?: (props: { trigger: React.ReactNode }) => React.ReactNode
  oAuthData?: {
    schema?: FormSchema[]
    is_oauth_custom_client_enabled?: boolean
    is_system_oauth_params_exists?: boolean
    client_params?: Record<string, unknown>
    redirect_uri?: string
  }
}
type OAuthData = NonNullable<AddOAuthButtonProps['oAuthData']>

const renderOwnTrigger: NonNullable<AddOAuthButtonProps['renderTrigger']> = ({ trigger }) => trigger

const AddOAuthButton = ({
  pluginPayload,
  buttonVariant = 'primary',
  buttonText = 'use oauth',
  className,
  buttonLeftClassName,
  buttonRightClassName,
  dividerClassName,
  disabled,
  onUpdate,
  renderTrigger = renderOwnTrigger,
  oAuthData,
}: AddOAuthButtonProps) => {
  const { t } = useTranslation(['common', 'plugin'])
  const [settingsDialog] = useState(() => createDialogHandle())
  const isSavingOAuthClient = useIsSavingOAuthClient(pluginPayload)
  // Only expose the picker where the OAuth callback persists the selection.
  const isVisibilityPickerSupported =
    pluginPayload.category === AuthCategory.tool ||
    pluginPayload.category === AuthCategory.datasource
  const [isVisibilityModalOpen, setIsVisibilityModalOpen] = useState(false)
  const [pendingVisibility, setPendingVisibility] = useState<CredentialPermission>(
    PermissionLevel.onlyMe,
  )
  const { mutateAsync: getPluginOAuthUrl, isPending: isGettingOAuthUrl } =
    useGetPluginOAuthUrlHook(pluginPayload)
  const clientQuery = useQuery(pluginOAuthClientSchemaQueryOptions(pluginPayload, !oAuthData))
  const client: OAuthData | undefined = oAuthData ?? clientQuery.data
  const {
    schema = [],
    is_oauth_custom_client_enabled = false,
    is_system_oauth_params_exists = false,
    client_params = {},
    redirect_uri,
  } = client ?? {}
  const isConfigured = is_system_oauth_params_exists || is_oauth_custom_client_enabled
  const handleOAuth = async () => {
    try {
      const { authorization_url } = await getPluginOAuthUrl(
        isVisibilityPickerSupported ? { visibility: pendingVisibility } : undefined,
      )
      if (!authorization_url) return

      openOAuthPopup(authorization_url, () => onUpdate?.())
      setIsVisibilityModalOpen(false)
    } catch {
      // The mutation cache reports the error. Keep the current UI state so the
      // user can retry without losing their visibility selection.
    }
  }
  const requestAuthorization = () => {
    if (!isVisibilityPickerSupported) {
      void handleOAuth()
      return
    }
    setPendingVisibility(PermissionLevel.onlyMe)
    setIsVisibilityModalOpen(true)
  }
  const settingsSchemas: FormSchema[] = is_system_oauth_params_exists
    ? [
        {
          name: '__oauth_client__',
          label: t(($) => $['auth.oauthClient'], { ns: 'plugin' }),
          type: FormTypeEnum.radio,
          options: [
            {
              label: t(($) => $['auth.default'], { ns: 'plugin' }),
              value: 'default',
            },
            {
              label: t(($) => $['auth.custom'], { ns: 'plugin' }),
              value: 'custom',
            },
          ],
          required: false,
        },
        ...schema.map((field) => ({
          ...field,
          show_on: [{ variable: '__oauth_client__', value: 'custom' }],
        })),
      ]
    : schema

  return (
    <>
      {renderTrigger({
        trigger: !client ? (
          clientQuery.errorUpdateCount > 0 ? (
            <LoadError
              variant="inline"
              isRetrying={clientQuery.isFetching}
              onRetry={() => void clientQuery.refetch()}
            />
          ) : (
            <Skeleton className="h-8 w-full rounded-lg" />
          )
        ) : isConfigured ? (
          <div className={cn('flex w-full', className)}>
            <Button
              variant={buttonVariant}
              className={cn(
                'h-8 min-w-0 flex-1 rounded-e-none p-0 hover:bg-components-button-primary-bg-hover',
                buttonLeftClassName,
              )}
              disabled={disabled}
              onClick={requestAuthorization}
            >
              <div className="truncate">{buttonText}</div>
              {is_oauth_custom_client_enabled && (
                <Badge
                  className="me-0.5"
                  tone={buttonVariant === 'primary' ? 'on-surface' : 'neutral'}
                >
                  {t(($) => $['auth.custom'], { ns: 'plugin' })}
                </Badge>
              )}
            </Button>
            <div
              className={cn(
                'h-4 w-px shrink-0 self-center bg-text-primary-on-surface opacity-[0.15]',
                dividerClassName,
              )}
            ></div>
            <DialogTrigger
              handle={settingsDialog}
              disabled={disabled}
              render={
                <IconButton
                  variant={buttonVariant}
                  aria-label={t(($) => $['auth.oauthClientSettings'], { ns: 'plugin' })}
                  size="lg"
                  className={cn(
                    'shrink-0 rounded-s-none hover:bg-components-button-primary-bg-hover',
                    buttonRightClassName,
                  )}
                >
                  <span className="i-ri-equalizer-2-line size-4" aria-hidden="true" />
                </IconButton>
              }
            />
          </div>
        ) : (
          <DialogTrigger
            handle={settingsDialog}
            disabled={disabled}
            render={<Button variant={buttonVariant} className="w-full" />}
          >
            {t(($) => $['auth.common.configureClient'], { ns: 'plugin' })}
          </DialogTrigger>
        ),
      })}
      <Dialog
        handle={settingsDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isSavingOAuthClient && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        <OAuthClientSettingsDialogContent
          pluginPayload={pluginPayload}
          disabled={disabled}
          schemas={settingsSchemas}
          redirectUri={redirect_uri}
          editValues={{
            ...client_params,
            __oauth_client__:
              is_system_oauth_params_exists && !is_oauth_custom_client_enabled
                ? 'default'
                : 'custom',
          }}
          hasOriginalClientParams={Object.keys(client_params).length > 0}
          onClose={() => settingsDialog.close()}
          onRequestAuthorization={requestAuthorization}
          onUpdate={onUpdate}
        />
      </Dialog>
      <OAuthVisibilityDialog
        open={isVisibilityModalOpen}
        onOpenChange={setIsVisibilityModalOpen}
        permission={pendingVisibility}
        onPermissionChange={setPendingVisibility}
        onConfirm={handleOAuth}
        loading={isGettingOAuthUrl}
      />
    </>
  )
}

export default memo(AddOAuthButton)
