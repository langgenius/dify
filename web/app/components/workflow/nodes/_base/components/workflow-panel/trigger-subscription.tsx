import type {
  SimpleSubscription,
  TriggerPlugin,
} from '@/app/components/plugins/plugin-detail-panel/subscription-list/types'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { CreateSubscriptionButton } from '@/app/components/plugins/plugin-detail-panel/subscription-list/create'
import { CreateButtonType } from '@/app/components/plugins/plugin-detail-panel/subscription-list/create/types'
import { LoadError } from '@/app/components/plugins/plugin-detail-panel/subscription-list/load-error'
import { SubscriptionSelectorEntry } from '@/app/components/plugins/plugin-detail-panel/subscription-list/selector-entry'
import { triggerSubscriptionsQueryOptions } from '@/service/trigger-queries'

type TriggerSubscriptionProps = {
  triggerPlugin: TriggerWithProvider
  subscriptionIdSelected?: string
  onSubscriptionChange: (subscription: SimpleSubscription) => void
  children: React.ReactNode
}

export const TriggerSubscription = ({
  triggerPlugin,
  subscriptionIdSelected,
  onSubscriptionChange,
  children,
}: TriggerSubscriptionProps) => {
  const language = useLanguage()
  const {
    data: subscriptions,
    errorUpdateCount,
    isFetching,
    refetch,
  } = useQuery(triggerSubscriptionsQueryOptions(triggerPlugin.name))
  const subscriptionCount = subscriptions?.length || 0
  const hasLoadError = !subscriptions && errorUpdateCount > 0
  const plugin: TriggerPlugin = {
    pluginId: triggerPlugin.plugin_id || '',
    name: triggerPlugin.label[language]!,
    provider: triggerPlugin.name,
    subscriptionSchema: triggerPlugin.subscription_schema,
    subscriptionConstructor: triggerPlugin.subscription_constructor,
  }

  return (
    <div className={cn('px-4', subscriptionCount > 0 && 'flex items-center justify-between pe-3')}>
      {hasLoadError && <LoadError isRetrying={isFetching} onRetry={() => void refetch()} />}
      {!hasLoadError && !subscriptionCount && (
        <CreateSubscriptionButton plugin={plugin} buttonType={CreateButtonType.FULL_BUTTON} />
      )}
      {children}
      {subscriptionCount > 0 && (
        <SubscriptionSelectorEntry
          plugin={plugin}
          selectedId={subscriptionIdSelected}
          onSelect={onSubscriptionChange}
        />
      )}
    </div>
  )
}
