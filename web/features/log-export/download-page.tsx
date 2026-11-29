'use client'

import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { API_PREFIX } from '@/config'
import { consoleQuery } from '@/service/console'

type LogExportDownloadPageProps = {
  workspaceId: string
  kind: 'conversation' | 'workflow' | 'agent'
  appId: string
  taskId: string
}

export function LogExportDownloadPage({
  workspaceId,
  kind,
  appId,
  taskId,
}: LogExportDownloadPageProps) {
  const { t } = useTranslation(['appLog', 'common'])
  const meta = { errorToast: false } as const
  const current = useQuery({
    ...consoleQuery.workspaces.current.summary.get.queryOptions({ meta }),
    staleTime: 0,
    retry: false,
  })
  const currentKnown = current.isSuccess && current.fetchStatus === 'idle'
  const isCurrent = currentKnown && current.data.id === workspaceId
  const workspaces = useQuery({
    ...consoleQuery.workspaces.get.queryOptions({ meta }),
    enabled: currentKnown && !isCurrent,
    staleTime: 0,
    retry: false,
  })
  const workspace = workspaces.data?.workspaces.find(({ id }) => id === workspaceId)
  const switchWorkspace = useMutation(
    consoleQuery.workspaces.switch.post.mutationOptions({
      meta,
      onSuccess: () => window.location.reload(),
    }),
  )

  const app = consoleQuery.apps.byAppId
  const appExports = kind === 'workflow' ? app.workflowLogExports : app.conversationLogExports
  const statusOptions =
    kind === 'agent'
      ? consoleQuery.agent.byAgentId.logExports.byTaskId.get.queryOptions({
          input: isCurrent ? { params: { agent_id: appId, task_id: taskId } } : skipToken,
          meta,
        })
      : appExports.byTaskId.get.queryOptions({
          input: isCurrent ? { params: { app_id: appId, task_id: taskId } } : skipToken,
          meta,
        })
  const status = useQuery({ ...statusOptions, staleTime: 0, retry: false })
  const isLoading =
    current.isPending ||
    current.isFetching ||
    (currentKnown &&
      (isCurrent
        ? status.isPending || status.isFetching
        : workspaces.isPending || workspaces.isFetching))
  const ready = isCurrent && status.isSuccess && status.data.status === 'ready'
  const canSwitch = currentKnown && !isCurrent && workspaces.isSuccess && workspace
  const failed = !isLoading && !ready && (!canSwitch || switchWorkspace.isError)
  const fileUrl =
    kind === 'agent'
      ? `${API_PREFIX}/agent/${appId}/log-exports/${taskId}/file`
      : `${API_PREFIX}/apps/${appId}/${kind}-log-exports/${taskId}/file`

  return (
    <section className="mx-auto flex w-full max-w-md flex-col items-start gap-4 px-6 py-12">
      <h1 className="title-2xl-semi-bold text-text-primary">{t(($) => $['export.title'])}</h1>
      {isLoading && (
        <p role="status" className="body-md-regular text-text-secondary">
          {t(($) => $['detail.loading'])}
        </p>
      )}
      {!isLoading && ready && (
        <>
          <p className="body-md-regular text-text-secondary">
            {t(($) => $['export.progressReady'])}
          </p>
          <a className={buttonVariants({ variant: 'primary' })} href={fileUrl}>
            {t(($) => $['operation.download'], { ns: 'common' })}
          </a>
        </>
      )}
      {!isLoading && canSwitch && (
        <>
          <p className="body-md-regular text-text-secondary">
            {t(($) => $['userProfile.workspace'], { ns: 'common' })} ·{' '}
            {workspace.name ?? workspace.id}
          </p>
          <Button
            variant="primary"
            loading={switchWorkspace.isPending || switchWorkspace.isSuccess}
            onClick={() => switchWorkspace.mutate({ body: { tenant_id: workspaceId } })}
          >
            {t(($) => $['operation.change'], { ns: 'common' })}
          </Button>
        </>
      )}
      {failed && (
        <p role="alert" className="body-md-regular text-text-secondary">
          {t(($) => $['operation.downloadFailed'], { ns: 'common' })}
        </p>
      )}
    </section>
  )
}
