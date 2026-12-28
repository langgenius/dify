import { Dialog } from '@langgenius/dify-ui/dialog'
import { useQuery } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { isPlainObject } from 'es-toolkit/predicate'
import { useAtomValue } from 'jotai'
import { getTriggerEventsQuota } from '@/app/components/billing/quota'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
import { createLocalStorageItem, useStorageValue } from '@/utils/storage'
import { TriggerEventsLimitDialogContent } from './index'

const isDismissedByWorkspace = (stored: unknown): stored is Record<string, unknown> =>
  isPlainObject(stored)

const dismissedByWorkspaceStorage = createLocalStorageItem('trigger-events-limit-dismissed', {
  is: isDismissedByWorkspace,
  defaultValue: {},
})

export function TriggerEventsLimitPrompt() {
  const currentWorkspaceId = useAtomValue(currentWorkspaceIdAtom)
  const dismissedByWorkspace = useStorageValue(dismissedByWorkspaceStorage)
  const { data: triggerEvents } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: ({ billing, trigger_event }) => ({
        plan: billing.subscription.plan,
        quota: getTriggerEventsQuota(trigger_event, billing.subscription.plan),
      }),
    }),
  )

  if (
    !currentWorkspaceId ||
    !triggerEvents ||
    triggerEvents.plan === 'team' ||
    triggerEvents.quota.limit === 'unlimited' ||
    triggerEvents.quota.usage < triggerEvents.quota.limit
  )
    return null

  const { resetInDays } = triggerEvents.quota
  const cycleTag =
    resetInDays !== undefined
      ? dayjs().startOf('day').add(resetInDays, 'day').format('YYYY-MM-DD')
      : triggerEvents.plan === 'sandbox'
        ? dayjs().endOf('month').format('YYYY-MM-DD')
        : 'none'
  const cycleKey = `${triggerEvents.plan}-${triggerEvents.quota.limit}-${cycleTag}`
  const dismissedCycle = Object.hasOwn(dismissedByWorkspace, currentWorkspaceId)
    ? dismissedByWorkspace[currentWorkspaceId]
    : undefined
  const dismissed = typeof dismissedCycle === 'string' && dismissedCycle === cycleKey

  return (
    <Dialog
      open={!dismissed}
      onOpenChange={(open) => {
        if (!open) {
          dismissedByWorkspaceStorage.set((current) => ({
            ...current,
            [currentWorkspaceId]: cycleKey,
          }))
        }
      }}
    >
      <TriggerEventsLimitDialogContent quota={triggerEvents.quota} />
    </Dialog>
  )
}
