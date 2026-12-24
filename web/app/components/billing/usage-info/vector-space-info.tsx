import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { getVectorSpaceQuota } from '../quota'
import { UsageInfo } from '../usage-info'
import {
  UsageCard,
  UsageCardHeader,
  UsageCardHelp,
  UsageCardIcon,
  UsageCardLabel,
  UsageCardTrack,
  UsageCardValue,
} from './usage-card'

type Props = {
  className?: string
  isSandboxPlan: boolean
}

export function VectorSpaceInfo({ className, isSandboxPlan }: Props) {
  const { t } = useTranslation(['billing'])
  const name = t(($) => $['usagePage.vectorSpace'], { ns: 'billing' })
  const tooltip = t(($) => $['usagePage.vectorSpaceTooltip'], { ns: 'billing' })
  const {
    data: vectorSpace,
    isLoading,
    isFetched,
  } = useQuery(consoleQuery.features.vectorSpace.get.queryOptions({ meta: { errorToast: false } }))

  // A refetch after a failure is loading again, but keeps the message on screen.
  if (isLoading && !isFetched) {
    return (
      <UsageCard className={className}>
        <UsageCardIcon className="i-ri-hard-drive-3-line" />
        <UsageCardHeader>
          <UsageCardLabel>{name}</UsageCardLabel>
          <UsageCardHelp>
            <p>{tooltip}</p>
          </UsageCardHelp>
        </UsageCardHeader>
        <UsageCardValue>
          <SkeletonText className="w-20 system-md-semibold" />
        </UsageCardValue>
        <UsageCardTrack />
      </UsageCard>
    )
  }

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
      tooltip={tooltip}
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
