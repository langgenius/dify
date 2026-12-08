'use client'
import type { VectorSpaceLimitationModel } from '@dify/contracts/api/console/features/types.gen'
import { useTranslation } from 'react-i18next'
import { getVectorSpaceQuota } from '../quota'
import { UsageInfo } from '../usage-info'
import { UsageCard, UsageCardHeader, UsageCardIcon, UsageCardLabel } from './usage-card'

type Props = {
  className?: string
  isSandboxPlan: boolean
  vectorSpace: VectorSpaceLimitationModel | undefined
}

export function VectorSpaceInfo({ className, isSandboxPlan, vectorSpace }: Props) {
  const { t } = useTranslation(['billing'])
  const name = t(($) => $['usagePage.vectorSpace'], { ns: 'billing' })

  if (!vectorSpace) {
    return (
      <UsageCard className={className}>
        <UsageCardIcon className="i-ri-hard-drive-3-line" />
        <UsageCardHeader>
          <UsageCardLabel>{name}</UsageCardLabel>
        </UsageCardHeader>
        <div className="system-xs-regular text-text-secondary">
          {t(($) => $['errors.unavailable'], { ns: 'billing' })}
        </div>
      </UsageCard>
    )
  }

  return (
    <UsageInfo
      className={className}
      iconClassName="i-ri-hard-drive-3-line"
      name={name}
      tooltip={t(($) => $['usagePage.vectorSpaceTooltip'], { ns: 'billing' }) as string}
      quota={getVectorSpaceQuota(vectorSpace)}
      unit="MB"
      storageMode
      storageThreshold={50}
      storageTooltip={t(($) => $['usagePage.storageThresholdTooltip'], { ns: 'billing' }) as string}
      isSandboxPlan={isSandboxPlan}
      usageUnknown={vectorSpace.usage_unknown}
    />
  )
}
