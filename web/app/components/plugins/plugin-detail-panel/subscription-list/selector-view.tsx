import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { SimpleSubscription, TriggerPlugin } from './types'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { AlertDialog, AlertDialogTrigger } from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  deleteTriggerSubscriptionMutationOptions,
  triggerSubscriptionsQueryOptions,
} from '@/service/trigger-queries'
import { CreateSubscriptionButton } from './create'
import { CreateButtonType } from './create/types'
import { DeleteSubscriptionDialogContent } from './delete-subscription-dialog'

type SubscriptionSelectorProps = {
  plugin: TriggerPlugin
  selectedId?: string
  onSelect: (subscription: SimpleSubscription) => void
}

export const SubscriptionSelectorView = ({
  plugin,
  selectedId,
  onSelect,
}: SubscriptionSelectorProps) => {
  const titleId = useId()

  const { t } = useTranslation(['common', 'pluginTrigger'])
  const { data: subscriptions } = useQuery(triggerSubscriptionsQueryOptions(plugin.provider))
  const deleteActionsRef = useRef<AlertDialogActions>(null)
  const { mutate: deleteSubscription, isPending: isDeleting } = useMutation(
    deleteTriggerSubscriptionMutationOptions({ meta: { errorToast: false } }),
  )
  const subscriptionCount = subscriptions?.length || 0

  return (
    <div className="w-[320px] p-1">
      {subscriptionCount > 0 && (
        <div className="ms-7 me-1.5 flex h-8 items-center justify-between">
          <div className="flex shrink-0 items-center gap-1">
            <span id={titleId} className="system-sm-semibold-uppercase text-text-secondary">
              {t(($) => $['subscription.listNum'], { ns: 'pluginTrigger', num: subscriptionCount })}
            </span>
            <Infotip>
              <InfotipTrigger aria-labelledby={titleId} />
              <InfotipContent aria-labelledby={titleId}>
                {t(($) => $['subscription.list.tip'], { ns: 'pluginTrigger' })}
              </InfotipContent>
            </Infotip>
          </div>
          <CreateSubscriptionButton
            plugin={plugin}
            buttonType={CreateButtonType.ICON_BUTTON}
            shape="circle"
          />
        </div>
      )}
      <AlertDialog<TriggerSubscription>
        actionsRef={deleteActionsRef}
        onOpenChange={(open, details) => {
          if (!open && isDeleting && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        {({ payload }) => (
          <>
            <div className="max-h-80 overflow-y-auto">
              {subscriptions?.map((subscription) => (
                <div
                  key={subscription.id}
                  className={cn(
                    'group flex w-full items-center justify-between rounded-lg p-1 text-start transition-colors',
                    'hover:bg-state-base-hover has-[.subscription-delete-btn:hover]:bg-state-destructive-hover!',
                    selectedId === subscription.id && 'bg-state-base-hover',
                  )}
                >
                  <button
                    type="button"
                    className="flex flex-1 items-center text-start"
                    onClick={() => onSelect(subscription)}
                  >
                    <div className="flex items-center">
                      {selectedId === subscription.id && (
                        <span
                          aria-hidden
                          className="me-2 i-ri-check-line size-4 shrink-0 text-text-accent"
                        />
                      )}
                      <span
                        aria-hidden
                        className={cn(
                          'me-1.5 i-ri-webhook-line size-3.5 text-text-secondary',
                          selectedId !== subscription.id && 'ms-6',
                        )}
                      />
                      <span className="system-md-regular leading-6 text-text-secondary">
                        {subscription.name}
                      </span>
                    </div>
                  </button>
                  <div className="flex w-0 shrink-0 items-center overflow-hidden opacity-0 group-hover:w-auto group-hover:overflow-visible group-hover:opacity-100 focus-within:w-auto focus-within:overflow-visible focus-within:opacity-100 has-data-popup-open:w-auto has-data-popup-open:overflow-visible has-data-popup-open:opacity-100">
                    <AlertDialogTrigger<TriggerSubscription>
                      payload={subscription}
                      render={
                        <IconButton
                          aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                          tone="destructive"
                          className="subscription-delete-btn shrink-0"
                        >
                          <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
                        </IconButton>
                      }
                    />
                  </div>
                </div>
              ))}
            </div>
            {payload && (
              <DeleteSubscriptionDialogContent
                subscription={payload}
                deleteSubscription={deleteSubscription}
                isDeleting={isDeleting}
                onDeleted={() => {
                  deleteActionsRef.current?.close()
                  if (payload.id === selectedId) onSelect({ id: '', name: '' })
                }}
              />
            )}
          </>
        )}
      </AlertDialog>
    </div>
  )
}
