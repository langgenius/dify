import type { LogDeletionTaskResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DeletionTarget } from './use-log-deletion'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { APP_PAGE_LIMIT } from '@/config'
import { formatLocalizedDateTime } from '@/features/log-export/utils'
import { LogPagination } from '@/features/logs/log-pagination'
import { consoleQuery } from '@/service/console'
import { LogDeletionScope } from './scope'
import { useDeletionCounts, useDeletionStatus } from './task-display'

type HistoryProps = {
  params: DeletionTarget
  timezone: string
}

export function LogDeletionHistory({ params, timezone }: HistoryProps) {
  const { t } = useTranslation(['appLog', 'common'])
  const title = t(($) => $['deletion.history'], { ns: 'appLog' })
  return (
    <Dialog>
      <DialogTrigger
        render={<Button type="button" variant="ghost" size="sm" className="min-w-0" />}
      >
        <span className="i-ri-history-line size-4" aria-hidden />
        <span className="truncate">{title}</span>
      </DialogTrigger>
      <DialogContent className="w-150">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <HistoryList
          key={'agent_id' in params ? params.agent_id : params.app_id}
          params={params}
          timezone={timezone}
        />
      </DialogContent>
    </Dialog>
  )
}

function HistoryList({ params, timezone }: HistoryProps) {
  const { t } = useTranslation(['appLog', 'common'])
  const [page, setPage] = useState(1)
  const [limit, setLimit] = useState(APP_PAGE_LIMIT)
  const query = { page, limit }
  const history = useQuery({
    ...('agent_id' in params
      ? consoleQuery.agent.byAgentId.logDeletions.get.queryOptions({ input: { params, query } })
      : consoleQuery.apps.byAppId.logDeletions.get.queryOptions({ input: { params, query } })),
    placeholderData: keepPreviousData,
    staleTime: 0,
    meta: { errorToast: false },
  })

  if (history.isError) {
    return (
      <DialogBody className="flex items-center gap-2">
        <p role="alert" className="system-sm-regular text-text-destructive">
          {t(($) => $['deletion.historyFailed'], { ns: 'appLog' })}
        </p>
        <Button variant="secondary" size="sm" onClick={() => void history.refetch()}>
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      </DialogBody>
    )
  }
  if (history.isPending || !history.data.items.length) {
    return (
      <DialogBody>
        <p role="status" className="py-6 text-center system-sm-regular text-text-tertiary">
          {t(($) => $[history.isPending ? 'export.loading' : 'deletion.noHistory'], {
            ns: 'appLog',
          })}
        </p>
      </DialogBody>
    )
  }

  return (
    <>
      <DialogBody key={history.data.page} aria-busy={history.isPlaceholderData}>
        <ol className="space-y-2">
          {history.data.items.map((task) => (
            <HistoryItem key={task.task_id} task={task} timezone={timezone} />
          ))}
        </ol>
      </DialogBody>
      {history.data.total > APP_PAGE_LIMIT && (
        <DialogFooter>
          <div className="@container w-full">
            <LogPagination
              page={page}
              limit={limit}
              total={history.data.total}
              isPlaceholderData={history.isPlaceholderData}
              onPageChange={setPage}
              onLimitChange={setLimit}
            />
          </div>
        </DialogFooter>
      )}
    </>
  )
}

function HistoryItem({ task, timezone }: { task: LogDeletionTaskResponse; timezone: string }) {
  const { t } = useTranslation(['appLog'])
  const locale = useLocale()
  const status = useDeletionStatus(task)
  const counts = useDeletionCounts(task)
  const error = task.error_message || task.error_code
  return (
    <li className="space-y-2 rounded-xl bg-background-section px-2 py-3 system-sm-regular wrap-anywhere text-text-secondary sm:px-3">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <span className="system-sm-semibold text-text-primary">{status}</span>
          <span className="system-xs-regular text-text-tertiary">
            {t(($) => $['deletion.submittedAt'])}{' '}
            <time dateTime={task.created_at}>
              {formatLocalizedDateTime(task.created_at, locale, timezone)}
            </time>
          </span>
        </div>
        <p className="system-xs-regular text-pretty break-keep">{counts}</p>
      </div>
      <LogDeletionScope filters={task.filters} timezone={timezone} />
      {error && <p className="text-text-destructive">{error}</p>}
    </li>
  )
}
