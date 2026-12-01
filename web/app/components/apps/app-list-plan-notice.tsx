'use client'

import { useTranslation } from 'react-i18next'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'

export function AppListPlanNotice({
  limit,
  canUpgrade,
  preview,
}: {
  limit: number
  canUpgrade: boolean
  preview: boolean
}) {
  const { t } = useTranslation(['app', 'billing'])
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
              {preview && !canUpgrade && (
                <> {t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })}</>
              )}
            </p>
          </div>
        </div>
        {canUpgrade && <UpgradeBtn size="custom" isShort className="h-8 rounded-lg px-2" />}
      </div>
    </div>
  )
}
