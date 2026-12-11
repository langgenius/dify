import type { ExternalAgentOverview } from '../model'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton, iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'
import { AgentCardRefreshDialog } from './agent-card-refresh-dialog'
import { EditExternalAgentConnection } from './edit-connection'
import { useExternalAgentCardRefresh } from './use-agent-card-refresh'

export type ExternalAgentConnectionProps = {
  overview: ExternalAgentOverview
  readOnly?: boolean
}

export function ExternalAgentConnection(props: ExternalAgentConnectionProps) {
  const { overview } = props
  const { t, i18n } = useTranslation(['agentRoster', 'common'])
  const docLink = useDocLink({ product: 'self-host' })
  const viewDocs = t(($) => $['userProfile.helpCenter'], { ns: 'common' })
  const canManage = useAtomValue(isCurrentWorkspaceManagerAtom)
  const canEditConnection = canManage && !props.readOnly
  const verificationId = useId()
  const tracingId = useId()
  const refreshButtonRef = useRef<HTMLButtonElement>(null)
  const refresh = useExternalAgentCardRefresh(overview.asset.id)
  const refreshLabel = t(($) => $['external.cardRefresh.action'])
  const capabilities = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions({ enabled: canEditConnection }),
  )
  const executionEnabled = capabilities.data?.enabled === true
  const executionDisabledReason =
    capabilities.data?.enabled === false ? t(($) => $['external.api.executionDisabled']) : undefined
  const profile = useQuery(userProfileQueryOptions())
  const members = useQuery(consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }))
  const connectedMember = members.data?.accounts.find(
    (member) => member.id === overview.connectedBy,
  )
  const connectedBy = connectedMember?.name ?? overview.connectedBy
  const tracing = useMutation(
    consoleQuery.externalAgents.byAgentId.tracing.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const verifiedAt = overview.verifiedAt ? Date.parse(overview.verifiedAt) : Number.NaN
  const verifiedDate = Number.isFinite(verifiedAt)
    ? new Intl.DateTimeFormat(i18n.language, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        timeZone: profile.data?.profile.timezone || undefined,
      }).format(verifiedAt)
    : null

  return (
    <div className="rounded-xl bg-background-section p-4">
      <Collapsible defaultOpen className="border-b border-divider-subtle pb-4">
        <div className="flex items-center gap-1.5">
          <span aria-hidden className="i-ri-link size-3.5 shrink-0 text-text-tertiary" />
          <h2 className="system-sm-semibold text-text-primary">
            {t(($) => $['external.overview.connection'])}
          </h2>
          <Tooltip>
            <TooltipTrigger
              render={
                <a
                  href={docLink('/use-dify/build/new-agent/external-agents#connect')}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={viewDocs}
                  className={iconButtonVariants({ size: 'xs' })}
                >
                  <span aria-hidden className="i-ri-book-open-line size-3.5" />
                </a>
              }
            />
            <TooltipContent side="bottom">{viewDocs}</TooltipContent>
          </Tooltip>
          <div className="ms-auto">
            {canEditConnection && <EditExternalAgentConnection overview={overview} />}
          </div>
          <CollapsibleTrigger
            className="group flex items-center justify-center rounded-sm"
            aria-label={t(($) => $['external.overview.connection'])}
          >
            <span
              aria-hidden
              className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-150 ease-out group-data-panel-open:rotate-90 motion-reduce:transition-none [&:dir(rtl)]:-scale-x-100 [&:dir(rtl)]:group-data-panel-open:-rotate-90"
            />
          </CollapsibleTrigger>
        </div>
        <CollapsiblePanel>
          <dl className="mt-2 space-y-2 system-xs-regular">
            <div>
              <dt className="py-0.5 text-text-tertiary">
                {t(($) => $['external.connection.endpoint'])}
              </dt>
              <dd className="font-mono leading-4.5 break-all text-text-secondary">
                {overview.endpoint}
              </dd>
            </div>
            <div className="grid grid-cols-[minmax(0,46%)_minmax(0,1fr)] gap-3 py-0.5">
              <dt className="text-text-tertiary">
                {t(($) => $['external.connection.authentication'])}
              </dt>
              <dd className="text-text-secondary">
                {overview.authentication === 'bearer'
                  ? t(($) => $['external.connection.bearerToken'])
                  : t(($) => $['external.connection.none'])}
              </dd>
            </div>
            <div className="grid grid-cols-[minmax(0,46%)_minmax(0,1fr)] gap-3 py-0.5">
              <dt className="text-text-tertiary">{t(($) => $['external.overview.protocol'])}</dt>
              <dd className="text-text-secondary">{overview.protocol || '—'}</dd>
            </div>
            <div className="grid grid-cols-[minmax(0,46%)_minmax(0,1fr)] gap-3 py-0.5">
              <dt className="flex items-center gap-1 text-text-tertiary">
                <span id={verificationId}>{t(($) => $['external.overview.verification'])}</span>
                <Infotip>
                  <InfotipTrigger aria-labelledby={verificationId} />
                  <InfotipContent aria-labelledby={verificationId}>
                    {t(($) => $['external.overview.verificationHint'])}
                  </InfotipContent>
                </Infotip>
              </dt>
              <dd className="flex min-w-0 items-center gap-1 text-text-secondary">
                {verifiedDate ? (
                  <time dateTime={new Date(verifiedAt).toISOString()}>
                    {t(($) => $['external.overview.verifiedAt'], { date: verifiedDate })}
                  </time>
                ) : (
                  '—'
                )}
                {canEditConnection && (
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <IconButton
                          ref={refreshButtonRef}
                          className="-my-1 ms-auto shrink-0"
                          aria-label={refreshLabel}
                          aria-description={executionDisabledReason}
                          aria-busy={refresh.pending}
                          disabled={refresh.pending || !executionEnabled}
                          focusableWhenDisabled
                          onClick={() => refresh.check(overview)}
                        >
                          <span
                            aria-hidden
                            className={cn(
                              'i-ri-refresh-line size-4',
                              refresh.pending && 'motion-safe:animate-spin',
                            )}
                          />
                        </IconButton>
                      }
                    />
                    <TooltipContent>{executionDisabledReason ?? refreshLabel}</TooltipContent>
                  </Tooltip>
                )}
              </dd>
            </div>
            <div className="grid grid-cols-[minmax(0,46%)_minmax(0,1fr)] gap-3 py-0.5">
              <dt className="text-text-tertiary">{t(($) => $['external.overview.connectedBy'])}</dt>
              <dd className="flex items-center gap-1.5 text-text-secondary">
                <Avatar aria-hidden size="xxs" className="border border-divider-regular">
                  <AvatarFallback className="bg-components-icon-bg-indigo-soft text-util-colors-indigo-indigo-600">
                    {getAvatarInitial(connectedBy)}
                  </AvatarFallback>
                  {connectedMember?.avatar_url && (
                    <AvatarImage src={connectedMember.avatar_url} alt="" />
                  )}
                </Avatar>
                {connectedBy}
              </dd>
            </div>
          </dl>
        </CollapsiblePanel>
      </Collapsible>
      {canEditConnection && (
        <AgentCardRefreshDialog
          agentId={overview.asset.id}
          handle={refresh.dialog}
          pending={refresh.pending}
          finalFocus={refreshButtonRef}
          onSave={refresh.save}
        />
      )}
      <div className="space-y-2 pt-4">
        <div className="flex items-center gap-1.5">
          <span aria-hidden className="i-ri-search-eye-line size-3.5 text-text-tertiary" />
          <h2 id={tracingId} className="system-sm-semibold text-text-primary">
            {t(($) => $['external.overview.tracing'])}
          </h2>
          <Infotip>
            <InfotipTrigger aria-labelledby={tracingId} />
            <InfotipContent aria-labelledby={tracingId}>
              {t(($) => $['external.overview.tracingHint'])}{' '}
              <TextLink
                href={docLink('/use-dify/build/new-agent/external-agents#internal-tracing')}
                target="_blank"
              >
                {t(($) => $['operation.learnMore'], { ns: 'common' })}
              </TextLink>
            </InfotipContent>
          </Infotip>
          {props.readOnly ? (
            <span className="ms-auto system-xs-regular text-text-tertiary">
              {overview.tracing
                ? t(($) => $['external.overview.tracingOn'])
                : t(($) => $['external.overview.tracingOff'])}
            </span>
          ) : (
            <Switch
              className="ms-auto"
              checked={overview.tracing}
              onCheckedChange={(enabled) =>
                tracing.mutate({ params: { agent_id: overview.asset.id }, body: { enabled } })
              }
              aria-labelledby={tracingId}
              disabled={
                !canManage ||
                tracing.isPending ||
                (!overview.tracing && !overview.traceabilitySupported)
              }
            />
          )}
        </div>
        <p className="system-xs-regular text-text-tertiary">
          {t(($) => $['external.overview.tracingDescription'])}
        </p>
        {tracing.isError && (
          <p role="alert" className="system-xs-regular text-text-destructive">
            {t(($) => $['external.api.saveFailed'])}
          </p>
        )}
      </div>
    </div>
  )
}
