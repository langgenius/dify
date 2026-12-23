'use client'

import type { ExternalAgentAssetResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ReactNode, Ref } from 'react'
import type {
  ExternalAgentConfirmationRequest,
  ExternalAgentEditRequest,
} from './external-agent-actions'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuLinkItem,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { useQuery } from '@tanstack/react-query'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { CardStatus } from '@/app/components/base/card-status'
import {
  ResourceCard,
  ResourceCardActions,
  ResourceCardDescription,
  ResourceCardFooter,
  ResourceCardFooterSeparator,
  ResourceCardFooterText,
  ResourceCardGrid,
  ResourceCardLink,
  ResourceCardTags,
} from '@/app/components/base/resource-card'
import { getAdjacentResourceCardEntries } from '@/app/components/base/resource-card/adjacent-entries'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import {
  getExternalAgentMonitoringPath,
  getExternalAgentOverviewPath,
  getReferencedAppPath,
} from '@/features/agent-v2/external-agent/routes'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { AgentCardHeader } from './agent-card-header'
import { AgentRosterTags } from './agent-roster-tags'
import { ExternalAgentEmptyState } from './external-agent-empty-state'

export type ExternalAgentListItem = {
  key: string
  name: string
  role: string
  description: string
  icon?: AppIconProps['icon']
  enabled: boolean
  connectedByMe: boolean
  createdAt: number
  updatedAt: number
  referenceCount?: number | null
  tags: ExternalAgentAssetResponse['tags']
  permissionKeys: ExternalAgentAssetResponse['permission_keys']
  apps?: readonly { id?: string; name: string; kind: 'workflow' | 'chatflow' }[]
}

type ExternalAgentListProps = {
  agents: readonly ExternalAgentListItem[]
  filtered: boolean
  onClearFilters: () => void
  emptyActions?: ReactNode
  editDialog?: DialogHandle<ExternalAgentEditRequest>
  confirmation?: AlertDialogHandle<ExternalAgentConfirmationRequest>
  canReadDetails?: boolean
  onOpenTagManagement: () => void
  viewportRef?: Ref<HTMLDivElement>
}

function ExternalAgentCard({
  agent,
  editDialog,
  confirmation,
  canReadDetails,
  onOpenTagManagement,
}: {
  agent: ExternalAgentListItem
  editDialog: ExternalAgentListProps['editDialog']
  confirmation: ExternalAgentListProps['confirmation']
  canReadDetails: boolean
  onOpenTagManagement: () => void
}) {
  const { t } = useTranslation(['agentRoster'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const nameId = useId()
  const descriptionId = useId()
  const statusId = useId()
  const itemRef = useRef<HTMLLIElement>(null)
  const menuTriggerRef = useRef<HTMLButtonElement>(null)
  const canEditTags = getAgentACLCapabilities(agent.permissionKeys).canEdit
  function actionTarget(): ExternalAgentEditRequest {
    return {
      agent,
      trigger: menuTriggerRef.current,
      adjacentFocusTargets: getAdjacentResourceCardEntries(itemRef.current),
    }
  }

  return (
    <ResourceCard
      ref={itemRef}
      aria-labelledby={nameId}
      className={cn('h-43', !agent.enabled && 'opacity-60')}
    >
      <ResourceCardLink
        render={
          <Link
            href={
              canReadDetails
                ? getExternalAgentOverviewPath(agent.key)
                : getExternalAgentMonitoringPath(agent.key)
            }
          />
        }
        aria-labelledby={nameId}
        aria-describedby={`${descriptionId}${agent.enabled ? '' : ` ${statusId}`}`}
      >
        <AgentCardHeader
          icon={agent.icon}
          iconFallback={{
            content: '🔗',
            background: 'var(--color-components-icon-bg-midnight-soft)',
          }}
          name={agent.name}
          nameId={nameId}
          role={agent.role}
        />
        <ResourceCardDescription id={descriptionId}>{agent.description}</ResourceCardDescription>
      </ResourceCardLink>
      {!agent.enabled && (
        <CardStatus id={statusId}>{t(($) => $['external.filters.disabled'])}</CardStatus>
      )}
      {editDialog && confirmation && (
        <ResourceCardActions>
          <Menu modal={false}>
            <MenuTrigger
              render={
                <IconButton
                  ref={menuTriggerRef}
                  size="lg"
                  aria-label={t(($) => $['roster.moreActions'], { name: agent.name })}
                  className="data-popup-open:bg-state-base-hover"
                >
                  <span aria-hidden className="i-ri-more-fill size-4.5" />
                </IconButton>
              }
            />
            <MenuContent align="end" className="min-w-40">
              <MenuItem
                className="gap-2"
                onClick={() => editDialog.openWithPayload(actionTarget())}
              >
                <span aria-hidden className="i-ri-edit-line size-4 text-text-tertiary" />
                {t(($) => $['external.editInfo'])}
              </MenuItem>
              <MenuItem
                className="gap-2"
                onClick={() => confirmation.openWithPayload({ ...actionTarget(), kind: 'toggle' })}
              >
                <span
                  aria-hidden
                  className={cn(
                    'size-4 text-text-tertiary',
                    agent.enabled ? 'i-ri-pause-circle-line' : 'i-ri-play-circle-line',
                  )}
                />
                {agent.enabled ? t(($) => $['external.disable']) : t(($) => $['external.enable'])}
              </MenuItem>
              <MenuSeparator />
              <MenuItem
                variant="destructive"
                className="gap-2"
                onClick={() => confirmation.openWithPayload({ ...actionTarget(), kind: 'delete' })}
              >
                <span aria-hidden className="i-ri-delete-bin-line size-4" />
                {t(($) => $['external.delete'])}
              </MenuItem>
            </MenuContent>
          </Menu>
        </ResourceCardActions>
      )}
      <ResourceCardTags>
        <AgentRosterTags
          id={agent.key}
          name={agent.name}
          tags={agent.tags}
          canEdit={canEditTags}
          onOpenTagManagement={onOpenTagManagement}
        />
      </ResourceCardTags>
      <ResourceCardFooter>
        {canReadDetails && (
          <>
            <ExternalAgentReferences agent={agent} />
            <ResourceCardFooterSeparator />
          </>
        )}
        <ResourceCardFooterText>
          {t(($) => $['external.updated'], { time: formatTimeFromNow(agent.updatedAt) })}
        </ResourceCardFooterText>
      </ResourceCardFooter>
    </ResourceCard>
  )
}

function ExternalAgentReferences({ agent }: { agent: ExternalAgentListItem }) {
  const { t } = useTranslation(['agentRoster'])
  const count = (
    <>
      <span aria-hidden className="i-custom-vender-agent-v2-plan size-3" />
      <span>
        {agent.referenceCount == null
          ? t(($) => $['external.api.apps'])
          : t(($) => $['external.appsCount'], { count: agent.referenceCount })}
      </span>
    </>
  )
  if (agent.referenceCount === 0) {
    return <span className="flex shrink-0 items-center gap-1">{count}</span>
  }

  const label = t(($) => $['external.references'], { name: agent.name })
  return (
    <Menu modal={false}>
      <MenuTrigger
        aria-label={label}
        className="relative -m-1 flex h-6 shrink-0 items-center gap-1 rounded-md p-1 hover:bg-state-base-hover data-popup-open:bg-state-base-hover"
      >
        {count}
      </MenuTrigger>
      <MenuContent align="start" className="w-66 max-w-[calc(100vw-2rem)]">
        <MenuGroup>
          <MenuGroupLabel className="pt-2 pb-1.5 system-xs-medium wrap-anywhere normal-case">
            {label}
          </MenuGroupLabel>
          <ExternalAgentReferencesContent agentId={agent.key} />
        </MenuGroup>
      </MenuContent>
    </Menu>
  )
}

function ExternalAgentReferencesContent({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const references = useQuery(
    consoleQuery.externalAgents.byAgentId.references.get.queryOptions({
      input: { params: { agent_id: agentId } },
    }),
  )
  return references.isPending ? (
    <p role="status" className="px-3 py-2 system-xs-regular text-text-tertiary">
      {t(($) => $.loading, { ns: 'common' })}
    </p>
  ) : (
    <>
      {references.isError && (
        <>
          <p role="alert" className="px-3 py-2 system-xs-regular text-text-tertiary">
            {t(($) => $['errorBoundary.title'], { ns: 'common' })}
          </p>
          <MenuItem
            closeOnClick={false}
            disabled={references.isFetching}
            onClick={() => void references.refetch()}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </MenuItem>
        </>
      )}
      {references.data &&
        (references.data.apps.length ? (
          references.data.apps.map((app) => (
            <MenuLinkItem
              key={app.app_id}
              render={<Link href={getReferencedAppPath(app.app_id)} />}
              className="h-auto min-h-8 gap-2 py-2 system-sm-regular"
            >
              <AppIcon
                size="xs"
                icon={app}
                fallback={{ content: app.mode === 'workflow' ? '🔄' : '💬' }}
              />
              <span className="min-w-0 wrap-break-word">{app.name}</span>
            </MenuLinkItem>
          ))
        ) : (
          <p className="px-3 py-2 system-xs-regular text-text-tertiary">
            {t(($) => $['external.overview.emptyApps'])}
          </p>
        ))}
    </>
  )
}

export function ExternalAgentList({
  agents,
  filtered,
  onClearFilters,
  emptyActions,
  editDialog,
  confirmation,
  canReadDetails = true,
  onOpenTagManagement,
  viewportRef,
}: ExternalAgentListProps) {
  const { t } = useTranslation(['agentRoster'])

  if (agents.length === 0) {
    return (
      <ExternalAgentEmptyState
        onClearFilters={filtered ? onClearFilters : undefined}
        actions={emptyActions}
      />
    )
  }

  return (
    <ScrollArea className="h-full">
      <ScrollAreaViewport
        ref={viewportRef}
        className="h-full"
        aria-label={t(($) => $['roster.tabs.external'])}
      >
        <ScrollAreaContent className="px-2 pt-2 pb-4 sm:px-8">
          <ResourceCardGrid aria-label={t(($) => $['roster.listLabel'])}>
            {agents.map((agent) => (
              <ExternalAgentCard
                key={agent.key}
                agent={agent}
                editDialog={editDialog}
                confirmation={confirmation}
                canReadDetails={canReadDetails}
                onOpenTagManagement={onOpenTagManagement}
              />
            ))}
          </ResourceCardGrid>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}
