'use client'

import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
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
 */
const EvaluationTargetAgentGuard = ({ agentId, children }: EvaluationTargetAgentGuardProps) => {
  const { t } = useTranslation(['evaluation', 'common'])
  const agentQuery = useQuery({
    ...consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params: { agent_id: agentId } },
    }),
    refetchOnMount: 'always',
    retry: false,
  })
  const agent = agentQuery.data

  if (!agentQuery.isFetchedAfterMount && !agentQuery.isError) {
    return (
      <div className="flex h-full items-center justify-center bg-background-default">
        <LoadingPlaceholder />
      </div>
    )
  }

  if (agentQuery.isError || !agent) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 bg-background-default px-6 text-center">
        <p role="alert" className="system-sm-regular text-text-secondary">
          {t(($) => $['entry.checkFailed'])}
        </p>
        <Button variant="secondary" onClick={() => void agentQuery.refetch()}>
          {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
        </Button>
      </div>
    )
  }

  if (!agent.access_ready)
    return <EvaluationUnpublishedPreview resourceType="agents" resourceId={agentId} />

  return children
}

export default EvaluationTargetAgentGuard
