import type {
  TriggerOAuthConfig,
  TriggerSubscriptionBuilder,
} from '@/app/components/workflow/block-selector/types'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useQuery } from '@tanstack/react-query'
import { useClipboard } from 'foxact/use-clipboard'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import BaseForm from '@/app/components/base/form/components/base/base-form'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import OptionCard from '@/app/components/workflow/nodes/_base/components/option-card'
import { toast } from '@/app/notifications'
import { triggerOAuthConfigQueryOptions } from '@/service/trigger-queries'
import {
  ClientTypeEnum,
  useOAuthClientState as useOAuthClientSettings,
} from './hooks/use-oauth-client-state'

type Props = {
  provider: string
  onClose: () => void
  showOAuthCreateModal: (builder: TriggerSubscriptionBuilder) => void
}

const CLIENT_TYPE_OPTIONS = [ClientTypeEnum.Default, ClientTypeEnum.Custom] as const

export function OAuthClientSettingsDialogContent(props: Props) {
  return (
    <DialogContent>
      <OAuthClientSettings {...props} />
    </DialogContent>
  )
}

function OAuthClientSettings(props: Props) {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const {
    data: oauthConfig,
    errorUpdateCount,
    isFetching,
    refetch,
  } = useQuery(triggerOAuthConfigQueryOptions(props.provider))

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['modal.oauth.title'], { ns: 'pluginTrigger' })}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      {oauthConfig ? (
        <OAuthClientSettingsForm {...props} oauthConfig={oauthConfig} />
      ) : (
        <DialogBody>
          {errorUpdateCount > 0 ? (
            <LoadError
              variant="inline"
              className="pb-6"
              isRetrying={isFetching}
              onRetry={() => void refetch()}
            />
          ) : (
            <LoadingPlaceholder className="pb-6" />
          )}
        </DialogBody>
      )}
    </>
  )
}

function OAuthClientSettingsForm({
  provider,
  oauthConfig,
  onClose,
  showOAuthCreateModal,
}: Props & { oauthConfig: TriggerOAuthConfig }) {
  const { t } = useTranslation(['common', 'plugin', 'pluginTrigger'])
  const redirectCopyLabelId = useId()
  const { copied: redirectCopied, copy: copyRedirectUri } = useClipboard({
    timeout: 2000,
    onCopyError: () => {
      toast.error(t(($) => $['operation.copyErrorFailed'], { ns: 'common' }))
    },
  })

  const oauthClientSettings = useOAuthClientSettings({
    oauthConfig,
    providerName: provider,
    onClose,
    showOAuthCreateModal,
  })
  const {
    clientType,
    setClientType,
    clientFormRef,
    oauthClientSchema,
    confirmButtonText,
    handleRemove,
    handleSave,
  } = oauthClientSettings

  const isCustomClient = clientType === ClientTypeEnum.Custom
  const showRemoveButton = oauthConfig.custom_enabled && oauthConfig.params && isCustomClient
  const showRedirectInfo = isCustomClient && oauthConfig.redirect_uri
  const showClientForm = isCustomClient && oauthClientSchema.length > 0

  const handleCopyRedirectUri = () => {
    void copyRedirectUri(oauthConfig.redirect_uri)
  }

  return (
    <>
      <DialogBody>
        <div className="mb-2 system-sm-medium text-text-secondary">
          {t(($) => $['subscription.addType.options.oauth.clientTitle'], {
            ns: 'pluginTrigger',
          })}
        </div>

        {oauthConfig.system_configured && (
          <div className="mb-4 flex w-full items-start justify-between gap-2">
            {CLIENT_TYPE_OPTIONS.map((option) => (
              <OptionCard
                key={option}
                title={t(($) => $[`subscription.addType.options.oauth.${option}`], {
                  ns: 'pluginTrigger',
                })}
                onSelect={() => setClientType(option)}
                selected={clientType === option}
                className="flex-1"
              />
            ))}
          </div>
        )}

        {showRedirectInfo && (
          <div className="mb-4 flex items-start gap-3 rounded-xl bg-background-section-burn p-4">
            <div className="rounded-lg border-[0.5px] border-components-card-border bg-components-card-bg p-2 shadow-xs shadow-shadow-shadow-3">
              <span
                aria-hidden="true"
                className="i-ri-information-2-fill size-5 shrink-0 text-text-accent"
              />
            </div>
            <div className="min-w-0 flex-1 text-text-secondary">
              <div className="system-sm-regular leading-4 whitespace-pre-wrap">
                {t(($) => $['modal.oauthRedirectInfo'], { ns: 'pluginTrigger' })}
              </div>
              <div className="my-1.5 system-sm-medium leading-4 break-all">
                {oauthConfig.redirect_uri}
              </div>
              <Button
                aria-labelledby={redirectCopyLabelId}
                variant="secondary"
                size="sm"
                onClick={handleCopyRedirectUri}
              >
                <span
                  aria-hidden="true"
                  className={
                    redirectCopied ? 'i-ri-check-line size-3.5' : 'i-ri-clipboard-line size-3.5'
                  }
                />
                <span id={redirectCopyLabelId}>
                  {redirectCopied
                    ? t(($) => $['operation.copied'], { ns: 'common' })
                    : t(($) => $['operation.copy'], { ns: 'common' })}
                </span>
              </Button>
            </div>
          </div>
        )}

        {showClientForm && (
          <BaseForm
            formSchemas={oauthClientSchema}
            ref={clientFormRef}
            savedValues={oauthConfig.params}
            labelClassName="system-sm-medium mb-2 block text-text-secondary"
            formClassName="space-y-4"
          />
        )}
      </DialogBody>
      <DialogFooter>
        {showRemoveButton && (
          <Button
            variant="secondary"
            className="me-auto text-components-button-destructive-secondary-text"
            onClick={handleRemove}
          >
            {t(($) => $['operation.remove'], { ns: 'common' })}
          </Button>
        )}
        <DialogClose render={<Button variant="secondary" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <div className="mx-1 h-4 w-px bg-divider-regular"></div>
        <Button onClick={() => handleSave(false)}>
          {t(($) => $['auth.saveOnly'], { ns: 'plugin' })}
        </Button>
        <Button variant="primary" onClick={() => handleSave(true)}>
          {confirmButtonText}
        </Button>
      </DialogFooter>
    </>
  )
}
