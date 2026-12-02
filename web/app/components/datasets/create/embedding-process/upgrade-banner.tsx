import type { FC } from 'react'
import { useTranslation } from 'react-i18next'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'

const UpgradeBanner: FC = () => {
  const { t } = useTranslation(['billing'])

  return (
    <div className="flex h-14 items-center rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-3 shadow-md">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-util-colors-orange-dark-orange-dark-50">
        <span
          aria-hidden
          className="i-custom-vender-solid-general-zap-fast h-4 w-4 text-util-colors-orange-dark-orange-dark-500"
        />
      </div>
      <div className="mx-3 grow text-[13px] font-medium text-text-secondary">
        {t(($) => $['plansCommon.documentProcessingPriorityUpgrade'], { ns: 'billing' })}
      </div>
      <UpgradeBtn loc="knowledge-speed-up" />
    </div>
  )
}

export default UpgradeBanner
