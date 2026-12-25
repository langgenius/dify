import { useTranslation } from 'react-i18next'

export function RbacUpgradeBanner({ onUpgrade }: { onUpgrade: () => void }) {
  const { t } = useTranslation(['billing', 'permission'])

  return (
    <div className="mb-4 flex flex-col gap-4 rounded-xl bg-linear-to-r from-components-input-border-active-prompt-1 to-components-input-border-active-prompt-2 p-4 ps-6 shadow-lg backdrop-blur-xs sm:flex-row sm:items-center sm:justify-between">
      <div className="space-y-1 text-text-primary-on-surface">
        <h4 className="title-xl-semi-bold">
          {t(($) => $['role.upgradeTip.title'], { ns: 'permission' })}
        </h4>
        <div className="system-sm-regular">
          {t(($) => $['role.upgradeTip.description'], { ns: 'permission' })}
        </div>
      </div>
      <button
        type="button"
        className="flex h-10 w-30 shrink-0 items-center justify-center rounded-3xl border-none bg-components-panel-bg p-0 system-md-semibold text-text-accent shadow-xs hover:opacity-95"
        onClick={onUpgrade}
      >
        {t(($) => $['upgradeBtn.encourageShort'], { ns: 'billing' })}
      </button>
    </div>
  )
}
