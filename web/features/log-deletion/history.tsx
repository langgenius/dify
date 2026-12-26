import type {
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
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
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { LogDeletionScope } from './scope'
import { useDeletionCounts, useDeletionStatus } from './task-display'
import { lostDeletionAccess } from './task-query'

type HistoryProps = {
  params: DeletionTarget
  identities?: LogExportIdentityLabel[]
  timezone: string
}

export function LogDeletionHistory(props: HistoryProps) {
  const { t } = useTranslation(['appLog', 'common'])
  const { params } = props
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
        <HistoryList key={'agent_id' in params ? params.agent_id : params.app_id} {...props} />
      </DialogContent>
    </Dialog>
  )
}

function HistoryList({ params, identities, timezone }: HistoryProps) {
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
    retry: false,
    meta: { errorToast: false },
  })

  const error = useRequestErrorMessage(
    history.error,
    t(($) => $['deletion.historyFailed'], { ns: 'appLog' }),
  )
  const data = lostDeletionAccess(history.error) ? undefined : history.data

  return (
    <>
      <DialogBody key={data?.page} aria-busy={history.isPlaceholderData} className="space-y-2">
        {error && (
          <div className="flex items-center gap-2">
            <p role="alert" className="system-sm-regular text-text-destructive">
              {error}
            </p>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              loading={history.isFetching}
              onClick={() => void history.refetch()}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        )}
        {!error && !data?.items.length && (
          <p role="status" className="py-6 text-center system-sm-regular text-text-tertiary">
            {t(($) => $[history.isPending ? 'export.loading' : 'deletion.noHistory'], {
              ns: 'appLog',
            })}
          </p>
        )}
        {data && data.items.length > 0 && (
          <ol className="space-y-2">
            {data.items.map((task) => (
              <HistoryItem
                key={task.task_id}
                task={task}
                identities={identities}
                timezone={timezone}
              />
            ))}
          </ol>
        )}
      </DialogBody>
      {data && data.total > APP_PAGE_LIMIT && (
        <DialogFooter>
          <div className="@container w-full">
            <LogPagination
              page={page}
              limit={limit}
              total={data.total}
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

function HistoryItem({
  task,
  identities,
  timezone,
}: {
  task: LogDeletionTaskResponse
  identities?: LogExportIdentityLabel[]
  timezone: string
}) {
  const { t } = useTranslation(['appLog'])
  const locale = useLocale()
  const status = useDeletionStatus(task)
  const counts = useDeletionCounts(task)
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
      <LogDeletionScope filters={task.filters} identities={identities} timezone={timezone} />
      {task.error_message && <p className="text-text-destructive">{task.error_message}</p>}
    </li>
  )
}
