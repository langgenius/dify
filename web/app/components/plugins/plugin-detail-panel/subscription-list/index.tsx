import type { PluginDetail } from '@/app/components/plugins/types'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { withErrorBoundary } from '@/app/components/base/error-boundary/with-error-boundary'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { triggerSubscriptionsQueryOptions } from '@/service/trigger-queries'
import { CreateSubscriptionButton } from './create'
import { CreateButtonType } from './create/types'
import { DeleteSubscriptionDialog } from './delete-subscription-dialog'
import SubscriptionCard from './subscription-card'

type SubscriptionListProps = {
  provider: string
  pluginDetail: PluginDetail
}

export const SubscriptionList = withErrorBoundary(
  ({ provider, pluginDetail }: SubscriptionListProps) => {
    const titleId = useId()
    const [deleteDialog] = useState(() => createAlertDialogHandle<TriggerSubscription>())
    const { t } = useTranslation(['pluginTrigger'])
    const {
      data: subscriptions,
      errorUpdateCount,
      isFetching,
      refetch,
    } = useQuery(triggerSubscriptionsQueryOptions(provider))

    if (!subscriptions) {
      return errorUpdateCount > 0 ? (
        <LoadError
          variant="inline"
          className="px-4 py-2"
          isRetrying={isFetching}
          onRetry={() => void refetch()}
        />
      ) : (
        <div className="flex items-center justify-center py-4">
          <LoadingPlaceholder />
        </div>
      )
    }

    const { trigger } = pluginDetail.declaration

    return (
      <div className="border-divider-subtle px-4 py-2">
        <div className="relative flex items-center justify-between">
          {subscriptions.length > 0 && (
            <div className="flex h-8 shrink-0 items-center gap-1">
              <span id={titleId} className="system-sm-semibold-uppercase text-text-secondary">
                {t(($) => $['subscription.listNum'], {
                  ns: 'pluginTrigger',
                  num: subscriptions.length,
                })}
              </span>
              <Infotip>
                <InfotipTrigger aria-labelledby={titleId} />
                <InfotipContent aria-labelledby={titleId}>
                  {t(($) => $['subscription.list.tip'], { ns: 'pluginTrigger' })}
                </InfotipContent>
              </Infotip>
            </div>
          )}
          <CreateSubscriptionButton
            plugin={{
              pluginId: pluginDetail.plugin_id,
              name: pluginDetail.name,
              provider,
              subscriptionSchema: trigger?.subscription_schema,
              subscriptionConstructor: trigger?.subscription_constructor,
            }}
            buttonType={
              subscriptions.length > 0 ? CreateButtonType.ICON_BUTTON : CreateButtonType.FULL_BUTTON
            }
          />
        </div>

        {subscriptions.length > 0 && (
          <div className="flex flex-col gap-1">
            {subscriptions.map((subscription) => (
              <SubscriptionCard
                key={subscription.id}
                data={subscription}
                deleteDialog={deleteDialog}
                pluginDetail={pluginDetail}
              />
            ))}
          </div>
        )}
        <DeleteSubscriptionDialog handle={deleteDialog} provider={provider} />
      </div>
    )
  },
)
