'use client'

import { useTranslation } from 'react-i18next'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'

type AppLimitProps = { limit: number; canUpgrade: boolean }

function AppLimitDescription({ limit, canUpgrade }: AppLimitProps) {
  const { t } = useTranslation(['app', 'billing'])
  return (
    <>
      {t(($) => $['studio.activeAppLimit.description'], { count: limit })}
      {!canUpgrade && <> {t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })}</>}
    </>
  )
}

export function AppCreationLimitDialog({
  limit,
  canUpgrade,
  open,
  onClose,
}: AppLimitProps & { open: boolean; onClose: () => void }) {
  const { t } = useTranslation(['app'])
  return (
    <PlanLimitDialog
      title={t(($) => $['studio.activeAppLimit.title'])}
      description={<AppLimitDescription limit={limit} canUpgrade={canUpgrade} />}
      upgradeLabelKey={canUpgrade ? undefined : null}
      open={open}
      onClose={onClose}
    />
  )
}

export function AppListPlanNotice({ limit, canUpgrade }: AppLimitProps) {
  const { t } = useTranslation(['app'])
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
              <AppLimitDescription limit={limit} canUpgrade={canUpgrade} />
            </p>
          </div>
        </div>
        {canUpgrade && <UpgradeBtn size="custom" isShort className="h-8 rounded-lg px-2" />}
      </div>
    </div>
  )
}
