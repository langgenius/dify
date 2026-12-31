import type { InSiteMessageActionItem } from './index'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router'
import { useLocale } from '#i18n'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import InSiteMessage from './index'

type NotificationBodyPayload = {
  actions: InSiteMessageActionItem[]
  main: string
}

function isValidActionItem(value: unknown): value is InSiteMessageActionItem {
  if (!value || typeof value !== 'object') return false

  const candidate = value as {
    action?: unknown
    data?: unknown
    text?: unknown
    type?: unknown
  }

  return (
    typeof candidate.text === 'string' &&
    (candidate.type === 'primary' ||
      candidate.type === 'default' ||
      candidate.type === 'outline') &&
    (candidate.action === 'link' || candidate.action === 'close') &&
    (candidate.data === undefined || typeof candidate.data !== 'function')
  )
}

function parseNotificationBody(body: string): NotificationBodyPayload | null {
  try {
    const parsed = JSON.parse(body) as {
      actions?: unknown
      main?: unknown
    }

    if (!parsed || typeof parsed !== 'object') return null

    if (typeof parsed.main !== 'string') return null

    const actions = Array.isArray(parsed.actions) ? parsed.actions.filter(isValidActionItem) : []

    return {
      main: parsed.main,
      actions,
    }
  } catch {
    return null
  }
}

/** Pages a notice links to, where it stays out of the way without being dismissed. */
const hiddenPathnames: ReadonlySet<string> = new Set(['/collaboration-demo'])

function InSiteMessageNotification() {
  const { t } = useTranslation(['common'])
  const locale = useLocale()
  const hidden = hiddenPathnames.has(useLocation().pathname)
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isCloudEdition = deploymentEdition === 'CLOUD'
  const dismissNotificationMutation = useMutation(
    consoleQuery.notification.dismiss.post.mutationOptions(),
  )

  const { data } = useQuery(
    consoleQuery.notification.get.queryOptions({
      input: { query: { language: locale } },
      enabled: isCloudEdition && !hidden,
    }),
  )

  const notification = data?.notifications?.[0]
  const parsedBody = notification ? parseNotificationBody(notification.body) : null

  if (hidden || !isCloudEdition || !notification || !notification.notification_id) return null

  const notificationId = notification.notification_id
  const fallbackActions: InSiteMessageActionItem[] = [
    {
      type: 'default',
      action_name: 'dismiss',
      text: t(($) => $['operation.close'], { ns: 'common' }),
      action: 'close',
    },
  ]

  const actions = parsedBody?.actions?.length ? parsedBody.actions : fallbackActions
  const main = parsedBody?.main ?? notification.body
  const handleAction = (action: InSiteMessageActionItem) => {
    if (action.action !== 'close') return

    dismissNotificationMutation.mutate({
      body: {
        notification_id: notificationId,
      },
    })
  }

  return (
    <InSiteMessage
      key={notificationId}
      notificationId={notificationId}
      title={notification.title}
      subtitle={notification.subtitle}
      headerBgUrl={notification.title_pic_url}
      lang={notification.lang}
      main={main}
      actions={actions}
      onAction={handleAction}
    />
  )
}

export default InSiteMessageNotification
