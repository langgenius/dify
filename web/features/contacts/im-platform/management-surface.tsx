'use client'

import type { ChannelSummary } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ContactImProviderDefinition } from './types'
import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import {
  createDialogHandle,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { skipToken, useIsMutating, useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { ContactImBindingContent } from './binding-dialog'
import { useContactsImPlatformOrganization } from './composition-context'
import { providerMetadata, toDetailView } from './credentials'
import { ContactEmailConfigContent } from './email-config-dialog'
import { channelError } from './hooks'
import { ContactImProviderCard, ContactImProviderCardSkeleton } from './provider-card'
import { ContactImSyncDetailsDialogContent } from './sync-details-dialog'
import { useContactImSyncResultUrlState, useContactImSyncRunUrlState } from './sync-run-url-state'
import { ContactImDirectorySyncSection } from './sync-section'
import { ContactImRepositoryErrorCode } from './types'

type BindingTarget = {
  integration: ChannelSummary | null
  provider: ContactImProviderDefinition
  replaceActiveProvider: boolean
  replacedIntegration?: ChannelSummary
}

function ConfigurationSession({ target, onClose }: { target: BindingTarget; onClose: () => void }) {
  const { t } = useTranslation(['contacts'])
  const describeRequestError = useRequestErrorDescriber()
  const channels = consoleQuery.workspaces.current.humanInput.v2.channels
  const email = useQuery(
    channels.email.byChannelId.get.queryOptions({
      input:
        target.integration?.kind === 'email'
          ? { params: { channel_id: target.integration.id } }
          : skipToken,
      meta: { errorToast: false },
    }),
  )
  const im = useQuery(
    channels.im.byChannelId.get.queryOptions({
      input:
        target.integration?.kind === 'im'
          ? { params: { channel_id: target.integration.id } }
          : skipToken,
      meta: { errorToast: false },
    }),
  )
  const detail = target.integration?.kind === 'email' ? email : im
  if (target.integration && !detail.data)
    return (
      <>
        <DialogHeader>
          <DialogTitle>
            {target.provider.provider === 'resend'
              ? t(($) => $['imPlatform.email.title'])
              : t(($) => $['imPlatform.bindingDialog.configureTitle'], {
                  provider: target.provider.displayName,
                })}
          </DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['action.close'])} />
        </DialogHeader>
        {detail.isError ? (
          <div role="alert" className="p-6">
            <p>
              {describeRequestError(
                detail.error,
                t(($) => $['imPlatform.loadError.description']),
              )}
            </p>
            <Button
              onClick={() => {
                void detail.refetch()
              }}
            >
              {t(($) => $['imPlatform.action.retry'])}
            </Button>
          </div>
        ) : (
          <LoadingPlaceholder
            className={target.provider.provider === 'resend' ? 'h-147' : 'h-79'}
          />
        )}
      </>
    )
  const integration = detail.data ? toDetailView(detail.data) : null
  return target.provider.provider === 'resend' ? (
    <ContactEmailConfigContent
      integration={integration}
      provider={target.provider}
      onClose={onClose}
    />
  ) : (
    <ContactImBindingContent
      integration={integration}
      provider={target.provider}
      replaceActiveProvider={target.replaceActiveProvider}
      replacedIntegration={target.replacedIntegration}
      onClose={onClose}
    />
  )
}

function DeleteChannelConfirm({
  target,
  onDeleted,
}: {
  target: ChannelSummary
  onDeleted: () => void
}) {
  const { t } = useTranslation(['contacts'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const channels = consoleQuery.workspaces.current.humanInput.v2.channels
  const deleteEmail = useMutation(
    channels.email.byChannelId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const deleteIM = useMutation(
    channels.im.byChannelId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const deleteMutation = target.kind === 'email' ? deleteEmail : deleteIM

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['imPlatform.delete.title'], {
            provider: providerMetadata[target.provider].name,
          })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['imPlatform.delete.description'])}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {deleteMutation.isError && (
        <AlertDialogBody>
          <div role="alert" className="text-text-destructive">
            {channelError(deleteMutation.error).code ===
            ContactImRepositoryErrorCode.ConfigurationUpdated
              ? t(($) => $['imPlatform.configurationUpdated'])
              : describeRequestError(
                  deleteMutation.error,
                  t(($) => $['imPlatform.delete.failed']),
                )}
          </div>
        </AlertDialogBody>
      )}
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={deleteMutation.isPending}>
          {tCommon(($) => $['operation.cancel'])}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton
          loading={deleteMutation.isPending}
          onClick={() => {
            deleteMutation.mutate(
              {
                params: { channel_id: target.id },
                query: { expected_config_version: target.config_version },
              },
              { onSuccess: onDeleted },
            )
          }}
        >
          {t(($) => $['imPlatform.delete.confirm'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}

export function ContactsImPlatformManagementSurface() {
  const { t } = useTranslation(['contacts'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const organization = useContactsImPlatformOrganization()
  const { data: deploymentEdition } = useQuery({
    ...systemFeaturesQueryOptions(),
    enabled: organization.canManage,
    select: (data) => data.deployment_edition,
  })
  const api = consoleQuery.workspaces.current.humanInput.v2
  const integrationsQuery = useQuery(
    api.channels.get.queryOptions({ enabled: organization.canManage, meta: { errorToast: false } }),
  )
  const providersQuery = useQuery(
    api.channelProviders.get.queryOptions({
      enabled: organization.canManage,
      meta: { errorToast: false },
    }),
  )
  const pendingCredentials = useIsMutating({ mutationKey: api.channels.key() }) > 0
  const pendingDelete =
    useIsMutating({
      mutationKey: api.channels.email.byChannelId.delete.key({ type: 'mutation' }),
    }) +
      useIsMutating({ mutationKey: api.channels.im.byChannelId.delete.key({ type: 'mutation' }) }) >
    0
  const [bindingDialog] = useState(() => createDialogHandle<BindingTarget>())
  const [replacementDialog] = useState(() => createAlertDialogHandle<ContactImProviderDefinition>())
  const [deleteDialog] = useState(() => createAlertDialogHandle<ChannelSummary>())
  const [syncRunId, setSyncRunId] = useContactImSyncRunUrlState()
  const [displayedSyncRunId, setDisplayedSyncRunId] = useState<string | null>(syncRunId)
  const [, setSyncResult] = useContactImSyncResultUrlState()
  const displayedSyncRun = syncRunId ?? displayedSyncRunId
  const integrations = integrationsQuery.data?.channels ?? []
  const emailProviders =
    deploymentEdition === 'CLOUD' ? (providersQuery.data?.email_providers ?? []) : []
  const providers = [...emailProviders, ...(providersQuery.data?.im_providers ?? [])].map(
    ({ provider }) => ({
      provider,
      displayName: providerMetadata[provider].name,
      requiredFields: providerMetadata[provider].fields,
    }),
  )
  const byProvider = new Map(integrations.map((integration) => [integration.provider, integration]))
  const configured = providers.filter((provider) => byProvider.has(provider.provider))
  const available = providers.filter((provider) => !byProvider.has(provider.provider))
  const activeIM = integrations.find((integration) => integration.kind === 'im')
  const openProvider = (provider: ContactImProviderDefinition) => {
    const integration = byProvider.get(provider.provider) ?? null
    if (provider.provider !== 'resend' && !integration && activeIM) {
      replacementDialog.openWithPayload(provider)
      return
    }
    bindingDialog.openWithPayload({ integration, provider, replaceActiveProvider: false })
  }
  const descriptions = {
    ding_talk: t(($) => $['imPlatform.provider.dingtalkDescription']),
    resend: t(($) => $['imPlatform.provider.emailDescription']),
    feishu: t(($) => $['imPlatform.provider.feishuDescription']),
    slack: t(($) => $['imPlatform.provider.slackDescription']),
    lark: t(($) => $['imPlatform.provider.larkDescription']),
    ms_teams: t(($) => $['imPlatform.provider.msTeamsDescription']),
    we_com: t(($) => $['imPlatform.provider.weComDescription']),
  }
  const statuses = {
    connected: t(($) => $['imPlatform.status.connected']),
    configured: t(($) => $['imPlatform.status.configured']),
    connection_failure: t(($) => $['imPlatform.status.connection_error']),
    invalid_credentials: t(($) => $['imPlatform.status.permission_issue']),
  }
  const cards = available.map((provider) => (
    <ContactImProviderCard
      key={provider.provider}
      actionAriaLabel={`${provider.displayName} — ${provider.provider !== 'resend' && activeIM ? t(($) => $['imPlatform.action.replace']) : t(($) => $['imPlatform.action.connect'])}`}
      actionDisabled={!organization.canManage}
      actionLabel={
        provider.provider !== 'resend' && activeIM
          ? t(($) => $['imPlatform.action.replace'])
          : t(($) => $['imPlatform.action.connect'])
      }
      description={descriptions[provider.provider]}
      mode="available"
      provider={provider}
      showAddIcon={provider.provider === 'resend' || !activeIM}
      onAction={() => openProvider(provider)}
    />
  ))
  if (!organization.canManage) return null
  if (integrationsQuery.isPending || providersQuery.isPending)
    return (
      <div
        role="status"
        aria-label={tCommon(($) => $.loading)}
        className="max-w-190 space-y-2 pt-2 pb-8"
      >
        <SkeletonText className="w-40 system-sm-medium-uppercase" />
        {Array.from({ length: 6 }, (_, index) => (
          <ContactImProviderCardSkeleton key={index} />
        ))}
      </div>
    )
  if (integrationsQuery.isError || providersQuery.isError)
    return (
      <div
        role="alert"
        className="max-w-190 rounded-xl border border-divider-subtle bg-background-default-subtle p-5"
      >
        <div className="system-md-semibold">{t(($) => $['imPlatform.loadError.title'])}</div>
        <p>
          {describeRequestError(
            integrationsQuery.error ?? providersQuery.error,
            t(($) => $['imPlatform.loadError.description']),
          )}
        </p>
        <Button
          onClick={() => {
            void integrationsQuery.refetch()
            void providersQuery.refetch()
          }}
        >
          {t(($) => $['imPlatform.loadError.retry'])}
        </Button>
      </div>
    )
  return (
    <div className="max-w-190 pb-8">
      <div className="space-y-2">
        {configured.map((provider) => {
          const integration = byProvider.get(provider.provider)
          if (!integration) return null
          return (
            <ContactImProviderCard
              key={provider.provider}
              actionDisabled={!organization.canManage}
              configureAriaLabel={t(($) => $['imPlatform.action.configureChannel'], {
                provider: provider.displayName,
              })}
              deleteAriaLabel={t(($) => $['imPlatform.action.deleteChannel'], {
                provider: provider.displayName,
              })}
              description={[
                integration.display_identifier,
                statuses[integration.status],
                integration.status === 'connection_failure' ||
                integration.status === 'invalid_credentials'
                  ? integration.status_description
                  : null,
              ]
                .filter(Boolean)
                .join(' · ')}
              mode="configured"
              provider={provider}
              onConfigure={() => openProvider(provider)}
              onDelete={() => {
                deleteDialog.openWithPayload(integration)
              }}
            />
          )
        })}
      </div>
      {activeIM && (
        <ContactImDirectorySyncSection
          integration={activeIM}
          onViewDetails={(runId) => {
            void setSyncRunId(runId)
          }}
        />
      )}
      {available.length > 0 &&
        (configured.length > 0 ? (
          <Collapsible defaultOpen className="mt-4 border-t border-divider-subtle pt-4">
            <CollapsibleTrigger className="group/collapsible mb-2 flex min-h-4 items-center gap-1 rounded-sm text-start system-sm-medium-uppercase text-text-tertiary">
              <span
                aria-hidden
                className="i-ri-arrow-down-s-line size-4 shrink-0 -rotate-90 group-data-panel-open/collapsible:rotate-0"
              />
              {t(($) => $['imPlatform.connectMore'])}
            </CollapsibleTrigger>
            <CollapsiblePanel className="space-y-2">{cards}</CollapsiblePanel>
          </Collapsible>
        ) : (
          <div className="space-y-2 pt-2">
            <h4 className="system-sm-medium-uppercase text-text-tertiary">
              {t(($) => $['imPlatform.chooseProvider'])}
            </h4>
            {cards}
          </div>
        ))}
      <Dialog
        handle={bindingDialog}
        disablePointerDismissal={pendingCredentials}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && pendingCredentials) {
            details.cancel()
          }
        }}
      >
        {({ payload: target }) =>
          target && (
            <DialogContent className={target.provider.provider === 'resend' ? 'w-130' : 'w-120'}>
              <ConfigurationSession target={target} onClose={() => bindingDialog.close()} />
            </DialogContent>
          )
        }
      </Dialog>
      <AlertDialog handle={replacementDialog}>
        {({ payload: provider }) =>
          provider && (
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {t(($) => $['imPlatform.replacement.title'], {
                    current: activeIM ? providerMetadata[activeIM.provider].name : '',
                    next: provider.displayName,
                  })}
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {t(($) => $['imPlatform.replacement.description'])}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton>
                  {tCommon(($) => $['operation.cancel'])}
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  tone="default"
                  onClick={() => {
                    bindingDialog.openWithPayload({
                      integration: null,
                      provider,
                      replaceActiveProvider: true,
                      replacedIntegration: activeIM,
                    })
                    replacementDialog.close()
                  }}
                >
                  {t(($) => $['imPlatform.replacement.confirm'])}
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          )
        }
      </AlertDialog>
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && pendingDelete) {
            details.cancel()
          }
        }}
      >
        {({ payload: target }) =>
          target && (
            <AlertDialogContent>
              <DeleteChannelConfirm target={target} onDeleted={() => deleteDialog.close()} />
            </AlertDialogContent>
          )
        }
      </AlertDialog>
      <Dialog
        open={Boolean(syncRunId)}
        onOpenChange={(open) => {
          if (open) return
          setDisplayedSyncRunId(syncRunId)
          void setSyncRunId(null)
          void setSyncResult(null)
        }}
        onOpenChangeComplete={(open) => {
          setDisplayedSyncRunId(open ? syncRunId : null)
        }}
      >
        <ContactImSyncDetailsDialogContent runId={displayedSyncRun} />
      </Dialog>
    </div>
  )
}
