import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { getVectorSpaceQuota } from '../quota'
import { UsageInfo } from '../usage-info'
import { UsageCardTrack, UsageCardValue } from './usage-card'

type Props = {
  className?: string
  isSandboxPlan: boolean
}

export function VectorSpaceInfo({ className, isSandboxPlan }: Props) {
  const { t } = useTranslation(['billing'])
  const {
    data: vectorSpace,
    isLoading,
    isFetched,
  } = useQuery(consoleQuery.features.vectorSpace.get.queryOptions({ meta: { errorToast: false } }))

  return (
    <UsageInfo
      className={className}
      iconClassName="i-ri-hard-drive-3-line"
      name={t(($) => $['usagePage.vectorSpace'], { ns: 'billing' })}
      tooltip={t(($) => $['usagePage.vectorSpaceTooltip'], { ns: 'billing' })}
      quota={vectorSpace && getVectorSpaceQuota(vectorSpace)}
      fallback={
        // A refetch after a failure is loading again, but keeps the message on screen.
        isLoading && !isFetched ? (
          <>
            <UsageCardValue>
              <SkeletonText className="w-20 system-md-semibold" />
            </UsageCardValue>
            <UsageCardTrack />
          </>
        ) : (
          <div className="system-xs-regular text-text-secondary">
            {t(($) => $['errors.unavailable'], { ns: 'billing' })}
          </div>
        )
      }
      unit="MB"
      storageMode
      storageThreshold={50}
      storageTooltip={t(($) => $['usagePage.storageThresholdTooltip'], { ns: 'billing' })}
      isSandboxPlan={isSandboxPlan}
      usageUnknown={vectorSpace?.usage_unknown}
    />
  )
}
