'use client'

import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useQueries } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { AppRetentionDialogContent } from '@/features/subscription-downgrade/app-retention-dialog'
import { AppRetentionNotice } from '@/features/subscription-downgrade/app-retention-notice'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { consoleQuery } from '@/service/console'

const appLimit = 5
const planEndDate = Date.UTC(2026, 10, 26)
const selectionDeadline = Date.UTC(2026, 11, 2)

export function HomeAppRetentionPreview({ recentApps }: { recentApps: RecentAppResponse[] }) {
  const { t } = useTranslation(['explore', 'common'])
  const locale = useLocale()
  const [open, setOpen] = useState(false)

  const showPreview =
    subscriptionDowngradePreview.enabled && subscriptionDowngradePreview.showAppRetentionNotice
  const appTagQueries = useQueries({
    queries:
      showPreview && open
        ? recentApps.map((app) =>
            consoleQuery.apps.byAppId.get.queryOptions({
              input: { params: { app_id: app.id } },
              select: (detail) => detail.tags,
              meta: { errorToast: false },
            }),
          )
        : [],
  })

  if (!showPreview) return null

  const dateFormat = new Intl.DateTimeFormat(locale, {
    month: 'long',
    day: 'numeric',
    timeZone: 'UTC',
  })
  const deadline = dateFormat.format(selectionDeadline)
  const candidates = recentApps.map((app, index) => ({
    id: app.id,
    name: app.name,
    mode: app.mode,
    icon: app,
    creatorName: app.author_name,
    tags: appTagQueries[index]?.data,
  }))
  const actionLabel = t(($) => $['appRetention.chooseApps'], { ns: 'explore' })

  return (
    <div className="px-8">
      <Dialog open={open} onOpenChange={setOpen}>
        <AppRetentionNotice
          title={t(($) => $['appRetention.noticeTitle'], {
            ns: 'explore',
            date: dateFormat.format(planEndDate),
          })}
          description={t(($) => $['appRetention.noticeDescription'], {
            ns: 'explore',
            limit: appLimit,
            date: deadline,
          })}
          action={
            <DialogTrigger render={<Button variant="secondary" size="medium" />}>
              {actionLabel}
            </DialogTrigger>
          }
        />
        <AppRetentionDialogContent
          candidates={candidates}
          tagsLoading={appTagQueries.some((query) => query.isPending)}
          tagsUnavailable={appTagQueries.some((query) => query.isError && !query.data)}
          defaultSelectedIds={candidates.slice(0, appLimit).map((app) => app.id)}
          limit={appLimit}
          onConfirm={() => setOpen(false)}
          labels={{
            title: actionLabel,
            description: t(($) => $['appRetention.dialogDescription'], {
              ns: 'explore',
              limit: appLimit,
            }),
            warning: t(($) => $['appRetention.warning'], { ns: 'explore' }),
            deadline: t(($) => $['appRetention.deadline'], {
              ns: 'explore',
              limit: appLimit,
              date: deadline,
            }),
            close: t(($) => $['operation.close'], { ns: 'common' }),
            confirm: t(($) => $['appRetention.confirm'], { ns: 'explore' }),
            count: (total) => t(($) => $['appRetention.appCount'], { ns: 'explore', total }),
            selection: (selected, limit) =>
              t(($) => $['appRetention.selection'], { ns: 'explore', selected, limit }),
          }}
        />
      </Dialog>
    </div>
  )
}
