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
import CornerLabel from '@/app/components/base/corner-label'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import {
  getExternalAgentMonitoringPath,
  getExternalAgentOverviewPath,
} from '@/features/agent-v2/external-agent/routes'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { getReferencedAppPath } from '../../agent-references'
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
      adjacentFocusTargets: getAdjacentFocusTargets(itemRef.current, (sibling) =>
        sibling.querySelector<HTMLAnchorElement>(':scope > a[href]'),
      ),
    }
  }

  return (
    <li
      ref={itemRef}
      aria-labelledby={nameId}
      className={cn(
        "group relative isolate h-43 min-w-0 overflow-hidden rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3 transition-shadow after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-xl after:content-[''] focus-within:bg-components-card-bg-alt hover:bg-components-card-bg-alt hover:shadow-md has-data-popup-open:bg-components-card-bg-alt has-data-popup-open:shadow-md has-[>a:focus-visible]:after:outline-2 has-[>a:focus-visible]:after:-outline-offset-2 has-[>a:focus-visible]:after:outline-state-accent-solid has-[>a:focus-visible]:after:outline-solid motion-reduce:transition-none",
        !agent.enabled && 'opacity-60',
      )}
    >
      <Link
        href={
          canReadDetails
            ? getExternalAgentOverviewPath(agent.key)
            : getExternalAgentMonitoringPath(agent.key)
        }
        aria-labelledby={nameId}
        aria-describedby={`${descriptionId}${agent.enabled ? '' : ` ${statusId}`}`}
        className="flex h-full min-w-0 flex-col rounded-xl pb-9 text-start outline-hidden"
      >
        <div className="flex w-full items-center gap-3 ps-3.5 pe-4 pt-3.5 pb-2">
          <AppIcon
            size="xl"
            shape="circle"
            icon={agent.icon}
            fallback={{
              content: '🔗',
              background: 'var(--color-components-icon-bg-midnight-soft)',
            }}
          />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
            <h2 id={nameId} className="truncate system-md-semibold text-text-secondary">
              {agent.name}
            </h2>
            <p className="truncate system-xs-regular text-text-tertiary">{agent.role}</p>
          </div>
        </div>
        <div className="w-full px-4 py-1 system-xs-regular text-text-tertiary">
          <p id={descriptionId} className="line-clamp-2 min-h-8">
            {agent.description}
          </p>
        </div>
      </Link>
      {!agent.enabled && (
        <span id={statusId} className="pointer-events-none absolute inset-e-0 top-[-0.5px]">
          <CornerLabel
            label={t(($) => $['external.filters.disabled'])}
            cornerClassName="rtl:-scale-x-100"
          />
        </span>
      )}
      <div className={cn('absolute inset-x-3 bottom-9', !canEditTags && 'pointer-events-none')}>
        <AgentRosterTags
          id={agent.key}
          name={agent.name}
          tags={agent.tags}
          canEdit={canEditTags}
          onOpenTagManagement={onOpenTagManagement}
        />
      </div>
      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex h-9 min-w-0 items-center gap-1.5 ps-4 pe-3 pt-2 pb-3 system-xs-regular text-text-tertiary">
        {canReadDetails && (
          <>
            <ExternalAgentReferences agent={agent} />
            <span aria-hidden className="text-text-quaternary">
              ·
            </span>
          </>
        )}
        <span className="min-w-0 truncate">
          {t(($) => $['external.updated'], { time: formatTimeFromNow(agent.updatedAt) })}
        </span>
      </div>
      {editDialog && confirmation && (
        <div className="pointer-events-none absolute inset-e-[-0.5px] top-[-0.5px] flex h-16 w-30 items-start justify-end bg-[linear-gradient(67deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] p-2 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 has-data-popup-open:opacity-100 rtl:bg-[linear-gradient(293deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] [@media(hover:none)]:opacity-100">
          <div className="pointer-events-none rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-lg backdrop-blur-xs group-focus-within:pointer-events-auto group-hover:pointer-events-auto has-data-popup-open:pointer-events-auto [@media(hover:none)]:pointer-events-auto">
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
                  onClick={() =>
                    confirmation.openWithPayload({ ...actionTarget(), kind: 'toggle' })
                  }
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
                  onClick={() =>
                    confirmation.openWithPayload({ ...actionTarget(), kind: 'delete' })
                  }
                >
                  <span aria-hidden className="i-ri-delete-bin-line size-4" />
                  {t(($) => $['external.delete'])}
                </MenuItem>
              </MenuContent>
            </Menu>
          </div>
        </div>
      )}
    </li>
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
        className="pointer-events-auto -m-1 flex h-6 shrink-0 items-center gap-1 rounded-md p-1 hover:bg-state-base-hover data-popup-open:bg-state-base-hover"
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
              render={<Link href={getReferencedAppPath(app.app_id, app.agent_id)} />}
              className="h-auto min-h-8 gap-2 py-2 system-sm-regular"
            >
              <AppIcon
                size="xs"
                icon={app}
                fallback={{ content: app.agent_id ? '🤖' : app.mode === 'workflow' ? '🔄' : '💬' }}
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
          <ul
            aria-label={t(($) => $['roster.listLabel'])}
            className={cn(MAIN_NAV_APP_CARD_GRID_CLASS_NAME, 'gap-2.5')}
          >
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
          </ul>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}
