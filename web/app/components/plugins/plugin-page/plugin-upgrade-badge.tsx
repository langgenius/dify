import { useTranslation } from 'react-i18next'
import PremiumBadge from '@/app/components/base/premium-badge'

export function PluginUpgradeBadge() {
  const { t } = useTranslation(['billing'])
  return (
    <PremiumBadge size="s" color="blue">
      <span className="px-1 system-xs-medium">
        {t(($) => $['upgradeBtn.encourageShort'], { ns: 'billing' })}
      </span>
    </PremiumBadge>
  )
}
