import type { DatasourceProviderAuthResponse } from '@dify/contracts/api/console/auth/types.gen'
import type { ReactNode } from 'react'
import type { FormSchema } from '@/app/components/base/form/types'
import type { AddApiKeyButtonProps } from '@/app/components/plugins/plugin-auth/authorize/add-api-key-button'
import type { AddOAuthButtonProps } from '@/app/components/plugins/plugin-auth/authorize/add-oauth-button'
import type { PluginPayload } from '@/app/components/plugins/plugin-auth/types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AddApiKeyButton from '@/app/components/plugins/plugin-auth/authorize/add-api-key-button'
import AddOAuthButton from '@/app/components/plugins/plugin-auth/authorize/add-oauth-button'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { providerConfigToFormSchema } from './utils'

type ConfigureProps = {
  item: DatasourceProviderAuthResponse
  pluginPayload: PluginPayload
  onUpdate?: () => void
  disabled?: boolean
}

type ConfigurePopoverProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  providerLabel: string
  canApiKey: number
  canOAuth: number
  oAuthTrigger?: ReactNode
  apiKeyButtonProps: AddApiKeyButtonProps
  credentialFormSchemas: FormSchema[]
  onUpdate: () => void
  disabled?: boolean
}

const ConfigurePopover = ({
  open,
  onOpenChange,
  providerLabel,
  canApiKey,
  canOAuth,
  oAuthTrigger,
  apiKeyButtonProps,
  credentialFormSchemas,
  onUpdate,
  disabled,
}: ConfigurePopoverProps) => {
  const { t } = useTranslation(['common'])

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger
        render={
          <Button
            aria-label={`${t(($) => $['dataSource.configure'], { ns: 'common' })} ${providerLabel}`}
            className="h-8"
            variant="secondary-accent"
          >
            <span className="i-ri-add-line size-4" aria-hidden="true" />
            {t(($) => $['dataSource.configure'], { ns: 'common' })}
          </Button>
        }
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        alignOffset={-4}
        className="border-none bg-transparent shadow-none"
      >
        <div className="w-60 space-y-1.5 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-2 shadow-lg">
          {!!canOAuth && oAuthTrigger}
          {!!canApiKey && !!canOAuth && (
            <div className="flex h-4 items-center p-2 system-2xs-medium-uppercase text-text-quaternary">
              <div className="me-2 h-px grow bg-linear-to-l from-[rgba(16,24,40,0.08)] rtl:bg-linear-to-r" />
              OR
              <div className="ms-2 h-px grow bg-linear-to-r from-[rgba(16,24,40,0.08)] rtl:bg-linear-to-l" />
            </div>
          )}
          {!!canApiKey && (
            <AddApiKeyButton
              {...apiKeyButtonProps}
              formSchemas={credentialFormSchemas}
              onUpdate={onUpdate}
              disabled={disabled}
            />
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

const Configure = ({ item, pluginPayload, onUpdate, disabled }: ConfigureProps) => {
  const { t } = useTranslation(['common', 'plugin'])
  const renderI18nObject = useRenderI18nObject()
  const providerLabel = renderI18nObject(item.label)
  const [open, setOpen] = useState(false)
  const canApiKey = item.credential_schema.length
  const credentialFormSchemas = useMemo(
    () => item.credential_schema.map(providerConfigToFormSchema),
    [item.credential_schema],
  )
  const oAuthData = item.oauth_schema
  const canOAuth = oAuthData?.client_schema.length ?? 0
  const oAuthButtonProps: AddOAuthButtonProps = useMemo(() => {
    return {
      buttonText: t(($) => $['auth.addOAuth'], { ns: 'plugin' }),
      pluginPayload,
    }
  }, [pluginPayload, t])

  const apiKeyButtonProps: AddApiKeyButtonProps = useMemo(() => {
    return {
      pluginPayload,
      buttonText: t(($) => $['auth.common.addApiKey'], { ns: 'plugin' }),
    }
  }, [pluginPayload, t])

  const handleUpdate = useCallback(() => {
    setOpen(false)
    onUpdate?.()
  }, [onUpdate])

  const renderConfigurePopover = (oAuthTrigger?: ReactNode) => (
    <ConfigurePopover
      open={open}
      onOpenChange={setOpen}
      providerLabel={providerLabel}
      canApiKey={canApiKey}
      canOAuth={canOAuth}
      oAuthTrigger={oAuthTrigger}
      apiKeyButtonProps={apiKeyButtonProps}
      credentialFormSchemas={credentialFormSchemas}
      onUpdate={handleUpdate}
      disabled={disabled}
    />
  )

  if (!oAuthData || !canOAuth) return renderConfigurePopover()

  return (
    <AddOAuthButton
      {...oAuthButtonProps}
      onUpdate={handleUpdate}
      oAuthData={{
        schema: oAuthData.client_schema.map(providerConfigToFormSchema),
        is_oauth_custom_client_enabled: oAuthData.is_oauth_custom_client_enabled,
        is_system_oauth_params_exists: oAuthData.is_system_oauth_params_exists,
        client_params: oAuthData.oauth_custom_client_params ?? undefined,
        redirect_uri: oAuthData.redirect_uri,
      }}
      disabled={disabled}
      renderTrigger={({ trigger }) => renderConfigurePopover(trigger)}
    />
  )
}

export default memo(Configure)
