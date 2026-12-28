import type {
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { LogDeletionFilterProps } from './filters'
import type { DeletionTarget } from './use-log-deletion'
import type { LogManagementProps } from '@/features/log-export/session'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogUpgradeNotice } from '@/features/log-export/dialog'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { LogDeletionPanel } from './filters'
import { LogDeletionHistory } from './history'
import { LogDeletionProgress } from './progress'
import { useTrackDeletion } from './result-state'
import { isDeletionActive } from './task-display'
import { useDeletionTask, useLatestDeletion } from './task-query'

export function LogManagementTabs<TParams extends DeletionTarget, TError>({
  params,
  appName,
  timezone,
  open,
  tab,
  onTabChange,
  requiresUpgrade,
  submitting,
  exportContent,
  titleRef,
  ...filters
}: LogManagementProps<TParams> & LogDeletionFilterProps<TParams, TError>) {
  const { t } = useTranslation(['appLog', 'common'])
  const describeError = useRequestErrorDescriber()
  const active = open && tab === 'delete'
  const [submitted, setSubmitted] = useState<{
    task: LogDeletionTaskResponse
    identities: LogExportIdentityLabel[]
  }>()
  const identities = [
    ...(submitted?.identities ?? filters.initial.identities ?? []),
    ...filters.options,
  ]
  const latest = useLatestDeletion(params, active)
  const existing = latest.data?.task
  const initial = submitted?.task ?? (existing && isDeletionActive(existing) ? existing : null)
  const detail = useDeletionTask(params, initial ?? undefined)
  const task = detail.data ?? initial
  useTrackDeletion(params, appName, initial?.task_id, active)

  let content: ReactNode
  if (detail.isError || (!submitted && latest.isError)) {
    const query = detail.isError ? detail : latest
    content = (
      <DialogBody className="flex items-center gap-2">
        <p role="alert" className="system-sm-regular text-text-destructive">
          {describeError(
            query.error,
            t(($) => $['deletion.statusFailed'], { ns: 'appLog' }),
          )}
        </p>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          loading={query.isFetching}
          onClick={() => void query.refetch()}
        >
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      </DialogBody>
    )
  } else if (task) {
    content = (
      <LogDeletionProgress
        key={task.task_id}
        task={task}
        params={params}
        timezone={timezone}
        identities={identities}
      />
    )
  } else if (latest.isPending) {
    content = (
      <DialogBody>
        <p role="status" className="system-sm-regular text-text-tertiary">
          {t(($) => $['export.loading'], { ns: 'appLog' })}
        </p>
      </DialogBody>
    )
  } else if (requiresUpgrade) {
    content = (
      <DialogBody>
        <LogUpgradeNotice action="delete" />
      </DialogBody>
    )
  } else {
    content = (
      <LogDeletionPanel
        {...filters}
        params={params}
        timezone={timezone}
        active={active}
        titleRef={titleRef}
        latestTaskId={existing?.task_id}
        onSubmitted={(task, identities) => setSubmitted({ task, identities })}
      />
    )
  }

  return (
    <Tabs className="contents" value={tab} onValueChange={onTabChange}>
      <div className="flex shrink-0 items-center justify-between gap-3 border-b border-divider-subtle ps-6 pe-4">
        <TabsList
          aria-label={t(($) => $['management.title'], { ns: 'appLog' })}
          className="shrink-0 gap-6"
        >
          <TabsTab value="export">{t(($) => $['operation.export'], { ns: 'common' })}</TabsTab>
          <TabsTab value="delete" disabled={submitting}>
            {t(($) => $['operation.delete'], { ns: 'common' })}
          </TabsTab>
          <TabsIndicator />
        </TabsList>
        {tab === 'delete' && (
          <LogDeletionHistory params={params} timezone={timezone} identities={identities} />
        )}
      </div>
      <TabsPanel
        keepMounted
        value="export"
        tabIndex={-1}
        className="flex min-h-0 flex-col data-hidden:hidden"
      >
        {exportContent}
      </TabsPanel>
      <TabsPanel
        keepMounted
        value="delete"
        tabIndex={-1}
        className="flex min-h-0 flex-col data-hidden:hidden"
      >
        {content}
      </TabsPanel>
    </Tabs>
  )
}
