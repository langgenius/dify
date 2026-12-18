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
import { currentWorkspaceLoadingAtom, isCurrentWorkspaceOwnerAtom } from '@/context/workspace-state'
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

function RetentionPrompt({
  adjustment,
  refresh,
  fallback,
}: {
  adjustment: OpenAdjustment
  refresh: () => unknown
  fallback?: ReactNode
}) {
  const { t } = useTranslation(['explore', 'common'])
  const locale = useLocale()
  const [open, setOpen] = useState(false)
  const [expired, setExpired] = useState(false)
  const expiration = useTimeout()
  const deadlineAt = adjustment.deadline_at
  const confirmation = useMutation(
    consoleQuery.billing.appRetentionAdjustment.confirm.post.mutationOptions({
      onSuccess: () => setOpen(false),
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
  const deadline = dateFormat.format(new Date(deadlineAt))
  const actionLabel = t(($) => $['appRetention.chooseApps'], { ns: 'explore' })

  return (
    <div className="px-8">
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
        <AppRetentionNotice
          title={t(($) => $['appRetention.noticeTitle'], {
            ns: 'explore',
            date: dateFormat.format(new Date(adjustment.window_started_at)),
          })}
          description={t(($) => $['appRetention.noticeDescription'], {
            ns: 'explore',
            limit,
            date: deadline,
          })}
          action={
            <DialogTrigger render={<Button variant="secondary" size="md" />}>
              {actionLabel}
            </DialogTrigger>
          }
        />
        <AppRetentionDialogContent
          candidates={candidates}
          defaultSelection={adjustment}
          limit={limit}
          isPending={confirmation.isPending}
          isUnavailable={isWindowUnavailable(confirmation.error)}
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
            warning: t(($) => $['appRetention.warning'], { ns: 'explore' }),
            deadline: t(($) => $['appRetention.deadline'], {
              ns: 'explore',
              limit,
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

function WorkspaceAppRetention({ fallback }: { fallback?: ReactNode }) {
  const { data, isPending, isFetching, isFetchedAfterMount, refetch } = useQuery(
    consoleQuery.billing.appRetentionAdjustment.get.queryOptions(),
  )
  if (!hasOpenWindow(data)) {
    const checkingWindow = isPending || (isFetching && !isFetchedAfterMount)
    return checkingWindow ? null : fallback
  }
  return (
    <RetentionPrompt
      key={data.adjustment_id}
      adjustment={data}
      refresh={refetch}
      fallback={fallback}
    />
  )
}

export function AppRetention({ fallback }: { fallback?: ReactNode }) {
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const isOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  if (deploymentEdition === 'CLOUD' && workspaceLoading) return null
  if (deploymentEdition !== 'CLOUD' || !isOwner) return fallback
  return <WorkspaceAppRetention fallback={fallback} />
}
