import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { currentWorkspaceAtom, currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { toExternalAgentOverview } from '../model'
import { ExternalAgentRequestState } from '../request-state'
import { ExternalAgentOverviewActions } from './actions'
import { ExternalAgentOverviewContent } from './content'
import { ExternalAgentIdentity } from './identity'

export function ExternalAgentOverviewPage({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster'])
  const navigate = useNavigate()
  const workspace = useAtomValue(currentWorkspaceAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const canRead = !workspaceLoading && ['owner', 'admin', 'editor'].includes(workspace.role)
  const detail = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: canRead ? { params: { agent_id: agentId } } : skipToken,
    }),
  )
  const status = getHttpErrorStatus(detail.error)
  const denied = !canRead || status === 403
  const missing = status === 404 || status === 410
  useEffect(() => {
    if (missing) void navigate('/agents?agent_type=external', { replace: true })
  }, [missing, navigate])
  useDocumentTitle(
    (denied || missing ? undefined : detail.data?.asset.name) ??
      t(($) => $['external.overview.title']),
  )
  if (missing) return null
  if (denied || !detail.data) {
    if (workspaceLoading || (canRead && detail.isPending))
      return <LoadingPlaceholder className="flex-1" />
    return (
      <ExternalAgentRequestState
        forbidden={denied}
        error={detail.error}
        retry={() => void detail.refetch()}
        retrying={detail.isFetching}
      />
    )
  }
  const overview = toExternalAgentOverview(detail.data)

  return (
    <div className="my-1 me-1 flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg bg-background-default">
      <div className="flex shrink-0 flex-wrap items-center gap-4 p-6">
        <ExternalAgentIdentity agent={overview.agent} />
        <ExternalAgentOverviewActions key={`${workspace.id}:${agentId}`} overview={overview} />
      </div>
      <div
        data-external-agent-overview-scroll
        className="@container/external-agent isolate min-h-0 flex-1 overflow-y-auto"
      >
        <ExternalAgentOverviewContent overview={overview} />
      </div>
    </div>
  )
}
