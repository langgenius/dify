'use client'

import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import EvaluationUnpublishedPreview from './unpublished-preview'

type EvaluationTargetAgentGuardProps = {
  agentId: string
  children: ReactNode
}

/**
 * Check the published agent snapshot before mounting Evaluation's configuration and run controls.
 * An agent that was never published gets a read-only preview that asks for a publish instead.
 * AgentDetailLayout observes the same query and owns its error and retry state.
 */
const EvaluationTargetAgentGuard = ({ agentId, children }: EvaluationTargetAgentGuardProps) => {
  const agentQuery = useQuery({
    ...consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params: { agent_id: agentId } },
    }),
    refetchOnMount: 'always',
  })
  const agent = agentQuery.data

  if (!agentQuery.isFetchedAfterMount || !agent) {
    return (
      <div className="flex h-full items-center justify-center bg-background-default">
        <LoadingPlaceholder />
      </div>
    )
  }

  if (!agent.access_ready)
    return <EvaluationUnpublishedPreview resourceType="agents" resourceId={agentId} />

  return children
}

export default EvaluationTargetAgentGuard
