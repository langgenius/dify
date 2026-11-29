import { validate as isUuid } from 'uuid'
import { LogExportDownloadPage } from '@/features/log-export/download-page'
import { notFound } from '@/next/navigation'

export default async function Page({
  params,
}: {
  params: Promise<{ workspaceId: string; kind: string; appId: string; taskId: string }>
}) {
  const { workspaceId, kind, appId, taskId } = await params
  if (
    !isUuid(workspaceId) ||
    !isUuid(appId) ||
    !isUuid(taskId) ||
    (kind !== 'conversation' && kind !== 'workflow' && kind !== 'agent')
  ) {
    notFound()
  }
  return (
    <LogExportDownloadPage workspaceId={workspaceId} kind={kind} appId={appId} taskId={taskId} />
  )
}
