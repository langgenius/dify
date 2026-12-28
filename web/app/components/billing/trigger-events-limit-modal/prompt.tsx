import type { BillingQuota } from '@/app/components/billing/quota'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useQuery } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { useAtomValue } from 'jotai'
import { getTriggerEventsQuota } from '@/app/components/billing/quota'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
import {
  createLocalStorageItem,
  createStorageItemFamily,
  isOneOf,
  useStorageValue,
} from '@/utils/storage'
import { TriggerEventsLimitDialogContent } from './index'

const TRIGGER_EVENTS_LOCALSTORAGE_PREFIX = 'trigger-events-limit-dismissed'

const dismissedStorage = createStorageItemFamily((storageKey: string) =>
  createLocalStorageItem(storageKey, {
    is: isOneOf('1'),
    format: 'text',
  }),
)

export function TriggerEventsLimitPrompt() {
  const currentWorkspaceId = useAtomValue(currentWorkspaceIdAtom)
  const { data: triggerEvents } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: ({ billing, trigger_event }) => ({
        plan: billing.subscription.plan,
        quota: getTriggerEventsQuota(trigger_event, billing.subscription.plan),
      }),
    }),
  )
  const resetInDays = triggerEvents?.quota.resetInDays
  const cycleTag =
    resetInDays !== undefined
      ? dayjs().startOf('day').add(resetInDays, 'day').format('YYYY-MM-DD')
      : triggerEvents?.plan === 'sandbox'
        ? dayjs().endOf('month').format('YYYY-MM-DD')
        : 'none'
  const storageKey =
    currentWorkspaceId &&
    triggerEvents &&
    triggerEvents.plan !== 'team' &&
    triggerEvents.quota.limit !== 'unlimited' &&
    triggerEvents.quota.usage >= triggerEvents.quota.limit
      ? `${TRIGGER_EVENTS_LOCALSTORAGE_PREFIX}-${currentWorkspaceId}-${triggerEvents.plan}-${triggerEvents.quota.limit}-${cycleTag}`
      : null
  return storageKey && triggerEvents ? (
    <CycleQuotaPrompt key={storageKey} storageKey={storageKey} quota={triggerEvents.quota} />
  ) : null
}

function CycleQuotaPrompt({ storageKey, quota }: { storageKey: string; quota: BillingQuota }) {
  const dismissedItem = dismissedStorage(storageKey)
  const dismissed = useStorageValue(dismissedItem) === '1'

  return (
    <Dialog
      open={!dismissed}
      onOpenChange={(open) => {
        if (!open) dismissedItem.set('1')
      }}
    >
      <TriggerEventsLimitDialogContent quota={quota} />
    </Dialog>
  )
}
