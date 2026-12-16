'use client'
import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import { useTranslation } from 'react-i18next'
import { formatNumber } from '@/utils/format'
import { ALL_PLANS } from '../config'
import {
  UsageCard,
  UsageCardHeader,
  UsageCardHelp,
  UsageCardHint,
  UsageCardIcon,
  UsageCardLabel,
  UsageCardValue,
} from '../usage-info/usage-card'

export function PlanLimitCards({ plan }: { plan: CloudPlan }) {
  const { t } = useTranslation(['billing'])
  const planInfo = ALL_PLANS[plan]
  const perMinute = t(($) => $['usagePage.perMinute'], { ns: 'billing' })

  return (
    <>
      <UsageCard>
        <UsageCardIcon className="i-custom-vender-workflow-api-aggregate" />
        <UsageCardHeader>
          <UsageCardLabel>
            {t(($) => $['usagePage.appRequestRateLimit'], { ns: 'billing' })}
          </UsageCardLabel>
          <UsageCardHelp>
            {t(($) => $['usagePage.appRequestRateLimitTooltip'], { ns: 'billing' })}
          </UsageCardHelp>
        </UsageCardHeader>
        <UsageCardValue>
          {formatNumber(planInfo.appRequestRateLimit)}
          <UsageCardHint>{perMinute}</UsageCardHint>
        </UsageCardValue>
      </UsageCard>
      <UsageCard>
        <UsageCardIcon className="i-ri-dashboard-2-line" />
        <UsageCardHeader>
          <UsageCardLabel>
            {t(($) => $['usagePage.knowledgeRequestRateLimit'], { ns: 'billing' })}
          </UsageCardLabel>
        </UsageCardHeader>
        <UsageCardValue>
          {formatNumber(planInfo.documentsRequestQuota)}
          <UsageCardHint>{perMinute}</UsageCardHint>
        </UsageCardValue>
      </UsageCard>
      <UsageCard>
        <UsageCardIcon className="i-ri-list-settings-line" />
        <UsageCardHeader>
          <UsageCardLabel>
            {t(($) => $['usagePage.documentProcessing'], { ns: 'billing' })}
          </UsageCardLabel>
          <UsageCardHelp>
            {t(($) => $['usagePage.documentProcessingTooltip'], { ns: 'billing' })}
          </UsageCardHelp>
        </UsageCardHeader>
        <UsageCardValue>
          {t(
            ($) => $[`usagePage.documentProcessingPriority.${planInfo.documentProcessingPriority}`],
            { ns: 'billing' },
          )}
        </UsageCardValue>
      </UsageCard>
      <UsageCard>
        <UsageCardIcon className="i-ri-stack-line" />
        <UsageCardHeader>
          <UsageCardLabel>
            {t(($) => $['usagePage.workflowExecutionQueue'], { ns: 'billing' })}
          </UsageCardLabel>
        </UsageCardHeader>
        <UsageCardValue>
          {t(($) => $[`usagePage.workflowExecutionSpeed.${planInfo.workflowExecution}`], {
            ns: 'billing',
          })}
        </UsageCardValue>
      </UsageCard>
    </>
  )
}
