'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { ALL_PLANS } from '@/app/components/billing/config'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { getCountQuota } from '@/app/components/billing/quota'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import upgradeGlow from './assets/plan-notice-upgrade-glow.svg'
import upgradeHighlight from './assets/plan-notice-upgrade-highlight.svg'

export function AppListPlanNotice() {
  // TODO(subscription-downgrade-preview): Remove this preview code after the downgrade and upgrade-permission APIs are integrated.
  const preview = subscriptionDowngradePreview.enabled
  const { data: isCloud } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const { data: quota } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: isCloud || preview,
      select: ({ apps }) => getCountQuota(apps),
    }),
  )
  const limit = quota?.limit
  const isOverLimit = isCloud && quota && typeof limit === 'number' && quota.usage > limit
  if (!preview && !isOverLimit) return null

  return (
    <AppLimitNotice
      limit={typeof limit === 'number' ? limit : ALL_PLANS.sandbox.buildApps}
      isCloud={isCloud === true}
      preview={preview}
    />
  )
}

function AppLimitNotice({
  limit,
  isCloud,
  preview,
}: {
  limit: number
  isCloud: boolean
  preview: boolean
}) {
  // TODO(subscription-downgrade-preview): Remove the display-only permission override after API integration.
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const canUpgrade = preview
    ? (subscriptionDowngradePreview.canUpgrade ?? isWorkspaceManager)
    : isWorkspaceManager
  const { t } = useTranslation(['app', 'billing'])
  const [_pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)

  return (
    <div className="px-8 pt-2 pb-3">
      <div className="relative isolate flex flex-wrap items-center justify-between gap-x-6 gap-y-3 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-3 shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 -z-1 bg-linear-123 from-components-badge-status-light-warning-halo to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-237"
        />
        <div role="status" className="flex min-w-0 flex-[1_1_16rem] items-start gap-1.5">
          <span
            aria-hidden
            className="mt-0.5 i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary"
          />
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className="system-md-semibold text-text-primary">
              {t(($) => $['studio.activeAppLimit.title'])}
            </p>
            <p className="text-[13px]/5 wrap-break-word text-text-tertiary">
              {t(($) => $['studio.activeAppLimit.description'], { count: limit })}
              {/* TODO(subscription-downgrade-preview): Replace preview with the real locked-app status. */}
              {preview && <> {t(($) => $['studio.activeAppLimit.lockedApps'])}</>}
            </p>
          </div>
        </div>
        {isCloud && canUpgrade && (
          <Button
            variant="ghost"
            className="relative shrink-0 border border-components-premium-badge-blue-stroke-stop-0 bg-linear-97 from-components-input-border-active-prompt-1 to-components-input-border-active-prompt-2 px-2 text-components-premium-badge-blue-text-stop-0 shadow-xs hover:brightness-110 rtl:bg-linear-263"
            onClick={() => void setPricing('open')}
          >
            <img
              alt=""
              src={upgradeHighlight.src}
              width={upgradeHighlight.width}
              height={upgradeHighlight.height}
              className="pointer-events-none absolute -inset-s-px -top-px max-w-none"
            />
            <img
              alt=""
              src={upgradeGlow.src}
              width={upgradeGlow.width}
              height={upgradeGlow.height}
              className="pointer-events-none absolute -inset-e-11.25 -bottom-11.25 max-w-none"
            />
            <span aria-hidden className="relative i-custom-public-common-sparkles-soft size-3.5" />
            <span className="relative">
              {t(($) => $['upgradeBtn.encourageShort'], { ns: 'billing' })}
            </span>
          </Button>
        )}
      </div>
    </div>
  )
}
