import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'

type PriorityLabelProps = {
  className?: string
}

const PriorityLabel = ({ className }: PriorityLabelProps) => {
  const { t } = useTranslation(['billing'])
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )

  if (deploymentEdition !== 'CLOUD' || plan === undefined) return null
  const priority = { sandbox: 'standard', professional: 'priority', team: 'top-priority' } as const
  const label = priority[plan]

  return (
    <div className={cn('ms-1 inline-flex shrink-0 items-center gap-1', className)}>
      <Badge tone="accent">
        {(plan === 'professional' || plan === 'team') && (
          <span aria-hidden="true" className="i-ri-aed-fill size-3" />
        )}
        {t(($) => $[`plansCommon.priority.${label}`], { ns: 'billing' })}
      </Badge>
      <Infotip>
        <InfotipTrigger
          aria-label={t(($) => $['plansCommon.documentProcessingPriority'], { ns: 'billing' })}
        />
        <InfotipContent>
          <InfotipTitle className="font-semibold text-text-primary">
            {t(($) => $['plansCommon.documentProcessingPriority'], { ns: 'billing' })}:{' '}
            {t(($) => $[`plansCommon.priority.${label}`], { ns: 'billing' })}
          </InfotipTitle>
          {label !== 'top-priority' && (
            <div className="mt-1">
              {t(($) => $['plansCommon.documentProcessingPriorityTip'], { ns: 'billing' })}
            </div>
          )}
        </InfotipContent>
      </Infotip>
    </div>
  )
}

export default PriorityLabel
