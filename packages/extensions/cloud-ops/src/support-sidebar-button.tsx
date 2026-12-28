import { consoleQuery } from '@dify/web-sdk/console'
import { toast } from '@dify/web-sdk/notifications'
import { systemFeaturesQueryOptions } from '@dify/web-sdk/state'
import { ZENDESK_WIDGET_KEY } from '@dify/web-sdk/utils'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { zendeskRuntime } from './zendesk/runtime'

const sidebarItemClassName =
  'flex h-8 w-full items-center gap-2 rounded-[10px] bg-components-main-nav-nav-button-bg px-2 py-1.5 text-start system-md-medium text-components-main-nav-nav-button-text outline-hidden -outline-offset-2 outline-state-accent-solid transition-colors hover:bg-components-main-nav-nav-button-bg-hover hover:text-components-main-nav-nav-button-text focus-visible:outline-2 focus-visible:outline-solid'

export function SupportSidebarButton({
  compact = false,
  showDivider = false,
}: {
  compact: boolean
  showDivider: boolean
}) {
  const { t } = useTranslation(['common'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const deploymentEdition = systemFeatures.deployment_edition
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const isPaidCloudPlan =
    deploymentEdition === 'CLOUD' && (plan === 'professional' || plan === 'team')
  const hasZendeskWidget = deploymentEdition === 'CLOUD' && Boolean(ZENDESK_WIDGET_KEY.trim())

  if (!isPaidCloudPlan || !hasZendeskWidget || systemFeatures.branding.enabled) return null

  const label = t(($) => $['userProfile.contactSupport'], { ns: 'common' })
  const openZendesk = () => {
    void zendeskRuntime.open(deploymentEdition).catch(() => {
      toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
    })
  }

  return (
    <div
      className={cn(
        'flex flex-col px-2 pb-2',
        showDivider ? 'gap-px pt-2' : 'pt-px',
        compact && 'items-center',
      )}
    >
      {showDivider && (
        <div className="w-full px-1 py-1.5">
          <Separator decorative className="bg-divider-subtle" />
        </div>
      )}
      <button
        type="button"
        className={cn(sidebarItemClassName, compact && 'size-8 justify-center p-0')}
        aria-label={compact ? label : undefined}
        title={compact ? label : undefined}
        onClick={openZendesk}
      >
        <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
          <span className="i-ri-message-3-line size-4.5" />
        </span>
        {!compact && (
          <span className="min-w-0 truncate" title={label}>
            {label}
          </span>
        )}
      </button>
    </div>
  )
}
