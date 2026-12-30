'use client'

import type { AppRetentionAdjustmentResponse } from '@dify/contracts/api/console/billing/types.gen'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import {
  currentWorkspaceAtom,
  currentWorkspaceLoadingAtom,
  isCurrentWorkspaceOwnerAtom,
} from '@/context/workspace-state'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { AppRetentionDialogContent } from './app-retention-dialog'
import { AppRetentionNotice } from './app-retention-notice'

type OpenAdjustment = AppRetentionAdjustmentResponse & {
  adjustment_id: string
  window_started_at: string
  deadline_at: string
}

function hasOpenWindow(
  adjustment: AppRetentionAdjustmentResponse | undefined,
): adjustment is OpenAdjustment {
  return (
    !!adjustment &&
    adjustment.status === 'open' &&
    adjustment.can_confirm &&
    adjustment.limit > 0 &&
    !!adjustment.adjustment_id &&
    !!adjustment.window_started_at &&
    !!adjustment.deadline_at &&
    Number.isFinite(Date.parse(adjustment.window_started_at)) &&
    Number.isFinite(Date.parse(adjustment.deadline_at))
  )
}

function isWindowUnavailable(error: unknown) {
  const status = getHttpErrorStatus(error)
  return status === 403 || status === 404 || status === 409
}

type AppRetentionProps = {
  fallback?: ReactNode
  placement?: 'banner' | 'recent'
  onConfirmed?: () => void
}

function RetentionPrompt({
  adjustment,
  refresh,
  fallback,
  placement,
  onConfirmed,
  refreshing,
}: AppRetentionProps & {
  adjustment: OpenAdjustment
  refresh: () => unknown
  refreshing: boolean
}) {
  const { t } = useTranslation(['explore', 'common'])
  const locale = useLocale()
  const { plan } = useAtomValue(currentWorkspaceAtom)
  const [open, setOpen] = useState(false)
  const [expired, setExpired] = useState(false)
  const expiration = useTimeout()
  const deadlineAt = adjustment.deadline_at
  const confirmation = useMutation(
    consoleQuery.billing.appRetentionAdjustment.confirm.post.mutationOptions({
      onSuccess: () => {
        setOpen(false)
        onConfirmed?.()
      },
      onError: (error) => {
        if (isWindowUnavailable(error)) void refresh()
      },
    }),
  )
  const errorMessage = useRequestErrorMessage(confirmation.error)

  useEffect(() => {
    expiration.start(Math.max(Date.parse(deadlineAt) - Date.now(), 0), () => {
      setExpired(true)
      void refresh()
    })
    return expiration.clear
  }, [deadlineAt, expiration, refresh])

  if (expired) return fallback

  const { candidates, limit } = adjustment
  const dateFormat = new Intl.DateTimeFormat(locale, {
    month: 'long',
    day: 'numeric',
    timeZone: 'UTC',
  })
  // Legacy Team renewal windows also span 168 hours but end on the renewal date.
  // Only translate a downgrade's seven-day cutoff into its inclusive last UTC day.
  const isDowngrade = plan === 'sandbox' || plan === 'professional'
  const dayMs = 24 * 60 * 60 * 1000
  const cutoff = Date.parse(deadlineAt)
  const fullWeek = cutoff - Date.parse(adjustment.window_started_at) === 7 * dayMs
  const deadline = dateFormat.format(isDowngrade && fullWeek ? cutoff - dayMs : cutoff)
  const actionLabel = t(($) => $['appRetention.chooseApps'], { ns: 'explore' })

  const description = t(($) => $['appRetention.noticeDescription'], {
    ns: 'explore',
    limit,
    date: deadline,
  })
  const action = (
    <DialogTrigger render={<Button variant="secondary" size="md" disabled={refreshing} />}>
      {actionLabel}
    </DialogTrigger>
  )
  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && confirmation.isPending) {
          details.cancel()
          return
        }
        if (nextOpen) confirmation.reset()
        setOpen(nextOpen)
      }}
    >
      {placement === 'recent' ? (
        <div className="mt-2 flex flex-col items-start gap-2">
          <p className="system-md-regular text-text-secondary">{description}</p>
          {action}
        </div>
      ) : (
        <div className="px-8">
          <AppRetentionNotice
            title={t(($) => $['appRetention.noticeTitle'], {
              ns: 'explore',
              date: dateFormat.format(new Date(adjustment.window_started_at)),
            })}
            description={description}
            action={action}
          />
        </div>
      )}
      <AppRetentionDialogContent
        candidates={candidates}
        defaultSelection={adjustment}
        limit={limit}
        isPending={confirmation.isPending}
        isUnavailable={refreshing || isWindowUnavailable(confirmation.error)}
        errorMessage={errorMessage}
        onConfirm={(selection) => {
          confirmation.mutate({
            body: {
              adjustment_id: adjustment.adjustment_id,
              app_ids: selection.filter(({ kind }) => kind === 'app').map(({ id }) => id),
              agent_ids: selection.filter(({ kind }) => kind === 'agent').map(({ id }) => id),
            },
          })
        }}
        labels={{
          title: actionLabel,
          description: t(($) => $['appRetention.dialogDescription'], { ns: 'explore', limit }),
          replaceHint: t(($) => $['appRetention.replaceHint'], { ns: 'explore' }),
          warning: isDowngrade
            ? t(($) => $['appRetention.downgradeWarning'], { ns: 'explore' })
            : t(($) => $['appRetention.warning'], { ns: 'explore' }),
          deadline: isDowngrade
            ? t(($) => $['appRetention.downgradeDeadline'], { ns: 'explore', date: deadline })
            : t(($) => $['appRetention.deadline'], { ns: 'explore', limit, date: deadline }),
          close: t(($) => $['operation.close'], { ns: 'common' }),
          confirm: t(($) => $['appRetention.confirm'], { ns: 'explore' }),
          count: (total) => t(($) => $['appRetention.appCount'], { ns: 'explore', total }),
          selection: (selected, limit) =>
            t(($) => $['appRetention.selection'], { ns: 'explore', selected, limit }),
        }}
      />
    </Dialog>
  )
}

function WorkspaceAppRetention({ fallback, ...props }: AppRetentionProps) {
  const { data, error, isPending, isFetching, isFetchedAfterMount, refetch } = useQuery(
    consoleQuery.billing.appRetentionAdjustment.get.queryOptions(),
  )
  if (!hasOpenWindow(data) || isWindowUnavailable(error)) {
    const checkingWindow = isPending || (isFetching && !isFetchedAfterMount)
    return checkingWindow ? null : fallback
  }
  return (
    <RetentionPrompt
      key={data.adjustment_id}
      adjustment={data}
      {...props}
      refreshing={isFetching}
      refresh={refetch}
      fallback={fallback}
    />
  )
}

export function AppRetention({ fallback, ...props }: AppRetentionProps) {
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const isOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  if (deploymentEdition === 'CLOUD' && workspaceLoading) return null
  if (deploymentEdition !== 'CLOUD' || !isOwner) return fallback
  return <WorkspaceAppRetention fallback={fallback} {...props} />
}
