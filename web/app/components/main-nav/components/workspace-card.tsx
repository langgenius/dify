'use client'

import type {
  GetWorkspacesCurrentSummaryResponse,
  MeteredCreditBalanceResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import {
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import {
  noop,
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WorkspaceAvatar } from '@/app/components/base/workspace-avatar'
import { isMeteredBalance } from '@/app/components/billing/hosted-credits/balance'
import { HostedCreditsDebtNotice } from '@/app/components/billing/hosted-credits/debt-notice'
import { exactCredits, overviewCredits } from '@/app/components/billing/hosted-credits/format'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import LicenseBadge from '@/app/components/header/license-badge'
import { buildIntegrationPath } from '@/app/components/integrations/routes'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { hasPermission } from '@/utils/permission'
import { basePath } from '@/utils/var'
import { formatCredits } from '../utils'
import { WorkspaceMenuItemContent } from './workspace-menu-content'
import WorkspacePlanBadge from './workspace-plan-badge'
import { WorkspaceSwitcher } from './workspace-switcher'

const workspaceMenuTriggerHeight = 36
const workspaceMenuAlignOffset = -28
const workspaceCardSkeletonClassName =
  'animate-pulse rounded bg-text-quaternary opacity-20 motion-reduce:animate-none'
function WorkspaceCardSkeleton({
  showCloudBilling,
  showPlanAction,
}: {
  showCloudBilling: boolean
  showPlanAction: boolean
}) {
  return (
    <div
      aria-hidden="true"
      className="overflow-hidden rounded-xl border border-components-card-border bg-components-card-bg shadow-xs"
    >
      <div className="flex w-full items-center gap-1.5 py-1.5 ps-1.5 pe-3">
        <div className={cn(workspaceCardSkeletonClassName, 'size-6 shrink-0 rounded-lg')} />
        <div className="flex min-w-0 grow items-center">
          <div className={cn(workspaceCardSkeletonClassName, 'h-4 w-32 max-w-full')} />
        </div>
        <div className={cn(workspaceCardSkeletonClassName, 'size-4 shrink-0')} />
      </div>
      {showCloudBilling && (
        <div className="flex items-center justify-center gap-1.5 border-t border-divider-subtle py-2 ps-2 pe-2.5">
          <div className="flex min-w-0 flex-1 items-center px-1">
            <div className={cn(workspaceCardSkeletonClassName, 'h-4 w-24 max-w-full')} />
          </div>
          {showPlanAction && (
            <div className={cn(workspaceCardSkeletonClassName, 'h-4 w-16 shrink-0')} />
          )}
        </div>
      )}
    </div>
  )
}

function WorkspaceCreditsLabel({
  credits,
  unit,
  hasTooltip,
}: {
  credits: string
  unit?: string
  hasTooltip: boolean
}) {
  const label = [credits, unit].filter(Boolean).join(' ')

  return (
    <span
      className="flex min-w-0 flex-1 items-baseline gap-0.5"
      title={hasTooltip ? undefined : label}
    >
      <span className="shrink-0 system-xs-medium">{`${credits}${unit ? ' ' : ''}`}</span>
      {unit && <span className="min-w-0 truncate system-xs-regular">{unit}</span>}
    </span>
  )
}

function WorkspaceCardTrigger({
  name,
  status,
  credits,
  meteredBalance,
  showCloudBilling,
  showPlanAction,
  planActionLabel,
  creditsHref,
  onPrefetchWorkspaces,
  onPlanClick,
}: {
  name: string
  status: ReactNode
  credits: number | null
  meteredBalance: MeteredCreditBalanceResponse | undefined
  showCloudBilling: boolean
  showPlanAction: boolean
  planActionLabel: string
  creditsHref: string
  onPrefetchWorkspaces: () => void
  onPlanClick: () => void
}) {
  const { t } = useTranslation(['billing', 'common', 'navigation'])
  const creditsUnit = t(($) => $['mainNav.workspace.creditsUnit'], { ns: 'navigation' })
  const openMenuLabel = t(($) => $['mainNav.workspace.openMenu'], { ns: 'navigation' })
  const isUnlimited = meteredBalance?.is_unlimited ?? credits === -1
  const formattedCredits = isUnlimited
    ? t(($) => $['license.unlimited'], { ns: 'common' })
    : meteredBalance
      ? overviewCredits(meteredBalance.signed_balance)
      : credits === null
        ? ''
        : formatCredits(credits)
  const creditsLink = (
    <Link
      href={creditsHref}
      className="flex min-w-0 flex-1 items-center gap-0.5 px-1 text-start text-text-tertiary -outline-offset-2 outline-state-accent-solid transition-colors hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-solid"
    >
      <span className="i-custom-vender-main-nav-credits size-3 shrink-0" aria-hidden />
      <WorkspaceCreditsLabel
        credits={formattedCredits}
        hasTooltip={!!meteredBalance && !isUnlimited}
        unit={isUnlimited ? undefined : creditsUnit}
      />
    </Link>
  )
  const showStatus = status !== undefined && status !== null

  return (
    <div className="overflow-hidden rounded-xl border border-components-card-border bg-components-card-bg text-start shadow-xs">
      <PopoverTrigger
        title={name}
        onMouseEnter={onPrefetchWorkspaces}
        onFocus={onPrefetchWorkspaces}
        className={cn(
          'flex w-full items-center gap-1.5 py-1.5 ps-1.5 pe-3 text-start transition-colors hover:bg-state-base-hover focus-visible:-outline-offset-2',
          showCloudBilling ? 'rounded-t-xl' : 'rounded-xl',
          'data-popup-open:bg-linear-to-b data-popup-open:from-background-section-burn data-popup-open:to-background-section',
        )}
      >
        <span aria-hidden="true" className="flex shrink-0">
          <WorkspaceAvatar name={name} size="sm" />
        </span>
        <div className="min-w-0 grow">
          <div className="flex min-w-0 items-center gap-1 pe-0.5">
            <span className="max-w-30 min-w-0 shrink truncate system-sm-medium text-text-primary">
              {name}
            </span>
            {showStatus && <span className="flex shrink-0 items-center">{status}</span>}
          </div>
        </div>
        <span aria-hidden className="i-ri-expand-up-down-line size-4 shrink-0 text-text-tertiary" />
        <span className="sr-only">{openMenuLabel}</span>
      </PopoverTrigger>
      {showCloudBilling && (
        <div className="flex items-center justify-center gap-1.5 border-t border-divider-subtle py-2 ps-2 pe-2.5">
          {(credits !== null || meteredBalance) &&
            (meteredBalance && !isUnlimited ? (
              <PreviewCard>
                <PreviewCardTrigger render={creditsLink} />
                <PreviewCardContent
                  side="top"
                  className="rounded-lg bg-gray-900 px-2 py-1.5 system-xs-medium text-text-primary-on-surface"
                >
                  <bdi dir="ltr">{exactCredits(meteredBalance.signed_balance)}</bdi> {creditsUnit}
                </PreviewCardContent>
              </PreviewCard>
            ) : (
              creditsLink
            ))}
          {showPlanAction && (
            <button
              type="button"
              title={planActionLabel}
              className="max-w-30 shrink-0 truncate px-1 system-xs-semibold-uppercase text-saas-dify-blue-accessible -outline-offset-2 outline-state-accent-solid transition-colors hover:text-saas-dify-blue-static-hover focus-visible:outline-2 focus-visible:outline-solid"
              onClick={onPlanClick}
            >
              {planActionLabel}
            </button>
          )}
        </div>
      )}
      {showCloudBilling && meteredBalance && (
        <div className="px-2 pb-2 empty:hidden">
          <HostedCreditsDebtNotice balance={meteredBalance} />
        </div>
      )}
    </div>
  )
}

function WorkspaceMenuHeader({
  name,
  status,
  showInviteMembers,
  settingsLabel,
  inviteMembersLabel,
  onOpenSettings,
  onInviteMembers,
}: {
  name: string
  status: ReactNode
  showInviteMembers: boolean
  settingsLabel: string
  inviteMembersLabel: string
  onOpenSettings: () => void
  onInviteMembers: () => void
}) {
  return (
    <div className="p-1">
      <div className="rounded-xl border-[0.5px] border-components-panel-border bg-linear-to-b from-background-section-burn to-background-section pb-2">
        <div className="flex h-16 items-center gap-2 px-3">
          <div className="flex min-w-0 flex-1 flex-col items-start justify-center gap-1">
            <PopoverTitle
              className="w-full min-w-0 truncate text-base/5 font-medium text-text-primary"
              title={name}
            >
              {name}
            </PopoverTitle>
            {status}
          </div>
          <WorkspaceAvatar name={name} size="lg" />
        </div>
        <button
          type="button"
          title={settingsLabel}
          className="flex h-8 w-full items-center gap-2 rounded-lg px-3 py-1 text-start outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={onOpenSettings}
        >
          <WorkspaceMenuItemContent
            icon={
              <span aria-hidden className="i-custom-vender-main-nav-workspace-settings size-4" />
            }
            label={settingsLabel}
          />
        </button>
        {showInviteMembers && (
          <button
            type="button"
            title={inviteMembersLabel}
            className="flex h-8 w-full items-center gap-2 rounded-lg px-3 py-1 text-start outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={onInviteMembers}
          >
            <WorkspaceMenuItemContent
              icon={<span aria-hidden className="i-ri-user-add-line size-4" />}
              label={inviteMembersLabel}
            />
          </button>
        )}
      </div>
    </div>
  )
}

type CurrentWorkspaceCardSource = Pick<
  GetWorkspacesCurrentSummaryResponse,
  'id' | 'name' | 'plan' | 'credits' | 'role' | 'metered_balance'
>

const selectCurrentWorkspaceCardData = (workspace: CurrentWorkspaceCardSource) => ({
  id: workspace.id,
  name: workspace.name,
  plan: workspace.plan,
  credits: workspace.credits,
  role: workspace.role,
  meteredBalance: isMeteredBalance(workspace.metered_balance)
    ? workspace.metered_balance
    : undefined,
})

export function WorkspaceCard() {
  const { t } = useTranslation(['billing', 'common', 'navigation'])
  const queryClient = useQueryClient()
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const currentWorkspaceQuery = useQuery(
    consoleQuery.workspaces.current.summary.get.queryOptions({
      select: selectCurrentWorkspaceCardData,
    }),
  )
  const [open, setOpen] = useState(false)
  const workspacesQueryOptions = consoleQuery.workspaces.get.queryOptions()
  const workspacesQuery = useQuery({
    ...workspacesQueryOptions,
    enabled: open,
  })
  const switchWorkspaceMutation = useMutation(
    consoleQuery.workspaces.switch.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const currentWorkspace = currentWorkspaceQuery.data
  const workspaces = workspacesQuery.data?.workspaces
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const [, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const isCloudEdition = deploymentEdition === 'CLOUD'
  const prefetchWorkspaces = () => {
    void queryClient.query(workspacesQueryOptions).catch(noop)
  }

  if (currentWorkspaceQuery.isPending || !currentWorkspace?.name) {
    return (
      <WorkspaceCardSkeleton showCloudBilling={isCloudEdition} showPlanAction={isCloudEdition} />
    )
  }

  const workspacePlan = currentWorkspace.plan
  const hasBillingPlan = workspacePlan !== null
  const showCloudBilling = isCloudEdition && hasBillingPlan
  const showPlanAction = showCloudBilling
  const isFreePlan = workspacePlan === 'sandbox'
  const planActionLabel = t(
    ($) => $[isFreePlan ? 'upgradeBtn.encourageShort' : 'upgradeBtn.plain'],
    { ns: 'billing' },
  )
  const showInviteMembers = hasPermission(workspacePermissionKeys, 'workspace.member.manage')
  const renderWorkspaceStatus = () => {
    if (deploymentEdition === 'CLOUD')
      return workspacePlan ? <WorkspacePlanBadge plan={workspacePlan} /> : null
    if (deploymentEdition === 'ENTERPRISE') return <LicenseBadge />
    return null
  }

  const handleSwitchWorkspace = async (tenant_id: string) => {
    try {
      if (currentWorkspace.id === tenant_id) return

      await switchWorkspaceMutation.mutateAsync({ body: { tenant_id } })
      location.assign(`${location.origin}${basePath}`)
    } catch (error) {
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    }
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <>
        <WorkspaceCardTrigger
          name={currentWorkspace.name}
          status={renderWorkspaceStatus()}
          credits={currentWorkspace.credits}
          meteredBalance={currentWorkspace.meteredBalance}
          showCloudBilling={showCloudBilling}
          showPlanAction={showPlanAction}
          planActionLabel={planActionLabel}
          creditsHref={
            currentWorkspace.meteredBalance && ['owner', 'admin'].includes(currentWorkspace.role)
              ? `${buildIntegrationPath('provider')}?view=usage`
              : buildIntegrationPath('provider')
          }
          onPrefetchWorkspaces={prefetchWorkspaces}
          onPlanClick={() => setPricing('open')}
        />
        <PopoverContent
          align="start"
          sideOffset={-workspaceMenuTriggerHeight}
          alignOffset={workspaceMenuAlignOffset}
          className="w-70 overflow-hidden bg-components-panel-bg-blur! p-0! backdrop-blur-[5px]"
        >
          <WorkspaceMenuHeader
            name={currentWorkspace.name}
            status={renderWorkspaceStatus()}
            showInviteMembers={showInviteMembers}
            settingsLabel={t(($) => $['mainNav.workspace.settings'], { ns: 'navigation' })}
            inviteMembersLabel={t(($) => $['mainNav.workspace.inviteMembers'], {
              ns: 'navigation',
            })}
            onOpenSettings={() => {
              setOpen(false)
              setSettingsDestination(hasBillingPlan ? 'billing' : 'members')
            }}
            onInviteMembers={() => {
              setOpen(false)
              setSettingsDestination('members')
            }}
          />
          <WorkspaceSwitcher
            workspaces={workspaces}
            isPending={workspacesQuery.isPending}
            onSwitchWorkspace={(workspaceId) => {
              setOpen(false)
              void handleSwitchWorkspace(workspaceId)
            }}
          />
        </PopoverContent>
      </>
    </Popover>
  )
}
