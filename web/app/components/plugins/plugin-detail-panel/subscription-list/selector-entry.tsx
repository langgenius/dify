import type { SimpleSubscription, TriggerPlugin } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { triggerSubscriptionsQueryOptions } from '@/service/trigger-queries'
import { SubscriptionSelectorView } from './selector-view'

type SubscriptionTriggerButtonProps = {
  provider: string
  selectedId?: string
  isOpen?: boolean
  className?: string
}

const SubscriptionTriggerButton = ({
  provider,
  selectedId,
  isOpen = false,
  className,
}: SubscriptionTriggerButtonProps) => {
  const { t } = useTranslation(['pluginTrigger'])
  const { data: subscriptions } = useQuery(triggerSubscriptionsQueryOptions(provider))

  const statusConfig = useMemo(() => {
    if (!selectedId) {
      if (isOpen) {
        return {
          label: t(($) => $['subscription.selectPlaceholder'], { ns: 'pluginTrigger' }),
          color: 'yellow' as const,
        }
      }
      return {
        label: t(($) => $['subscription.noSubscriptionSelected'], { ns: 'pluginTrigger' }),
        color: 'red' as const,
      }
    }

    if (subscriptions && subscriptions.length > 0) {
      const selectedSubscription = subscriptions.find((sub) => sub.id === selectedId)

      if (!selectedSubscription) {
        return {
          label: t(($) => $['subscription.subscriptionRemoved'], { ns: 'pluginTrigger' }),
          color: 'red' as const,
        }
      }

      return {
        label: selectedSubscription.name,
        color: 'green' as const,
      }
    }

    return {
      label: t(($) => $['subscription.noSubscriptionSelected'], { ns: 'pluginTrigger' }),
      color: 'red' as const,
    }
  }, [selectedId, subscriptions, t, isOpen])

  return (
    <button
      type="button"
      className={cn(
        'flex h-8 items-center gap-1 rounded-lg px-2 transition-colors',
        'hover:bg-state-base-hover-alt',
        isOpen && 'bg-state-base-hover-alt',
        className,
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'i-ri-webhook-line size-3.5 shrink-0 text-text-secondary',
          statusConfig.color === 'red' && 'text-components-button-destructive-secondary-text',
        )}
      />
      <span
        className={cn(
          'truncate system-xs-medium text-components-button-ghost-text',
          statusConfig.color === 'red' && 'text-components-button-destructive-secondary-text',
        )}
      >
        {statusConfig.label}
      </span>
      <span
        aria-hidden="true"
        className={cn(
          'ms-auto i-ri-arrow-down-s-line size-4 shrink-0 text-text-quaternary transition-transform',
          isOpen && 'rotate-180',
          statusConfig.color === 'red' && 'text-components-button-destructive-secondary-text',
        )}
      />
    </button>
  )
}

export const SubscriptionSelectorEntry = ({
  plugin,
  selectedId,
  onSelect,
}: {
  plugin: TriggerPlugin
  selectedId?: string
  onSelect: (subscription: SimpleSubscription) => void
}) => {
  const [isOpen, setIsOpen] = useState(false)

  return (
    <Popover open={isOpen} onOpenChange={setIsOpen}>
      <PopoverTrigger
        render={(props, state) => (
          <div {...props}>
            <SubscriptionTriggerButton
              provider={plugin.provider}
              selectedId={selectedId}
              isOpen={state.open}
            />
          </div>
        )}
      />
      <PopoverContent
        align="start"
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="rounded-xl border border-components-panel-border bg-components-panel-bg shadow-lg">
          <SubscriptionSelectorView
            plugin={plugin}
            selectedId={selectedId}
            onSelect={(subscription) => {
              onSelect(subscription)
              setIsOpen(false)
            }}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
