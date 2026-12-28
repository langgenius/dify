import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { WorkflowRunningStatus } from '../types'

/** Fills the tracing tab while a run has no node to list, which it may end without. */
export function EmptyTracing({ status }: { status?: string }) {
  const { t } = useTranslation(['common'])
  const mayStillReportNodes =
    !status || status === WorkflowRunningStatus.Running || status === WorkflowRunningStatus.Waiting
  if (mayStillReportNodes) return <LoadingPlaceholder />

  return (
    <p className="system-sm-regular text-text-tertiary">{t(($) => $.noData, { ns: 'common' })}</p>
  )
}
