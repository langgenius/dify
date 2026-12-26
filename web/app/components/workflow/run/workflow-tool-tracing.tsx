import type { ReactNode } from 'react'
import type { TracingPanelProps } from './tracing-panel'
import type { WorkflowRunInfo } from './workflow-tool-tracing-context'
import type { NodeTracing } from '@/types/workflow'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { noop, useQuery } from '@tanstack/react-query'
import { use, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { AgentInputTruncationContext } from './agent-input-truncation-context'
import { tracingItemClassName, tracingItemHeaderClassName } from './tracing-item'

const resolveUnknownNodeTitle = () => undefined

export default function WorkflowToolTracing({
  node,
  workflowRun,
  onBack,
  renderTracingPanel,
}: {
  node: NodeTracing
  workflowRun: WorkflowRunInfo
  onBack: () => void
  renderTracingPanel: (props: TracingPanelProps) => ReactNode
}) {
  const { t } = useTranslation(['workflow', 'common'])
  const resolveParentNodeTitle = use(AgentInputTruncationContext)
  const isActive = workflowRun.status === 'running' || workflowRun.status === 'paused'
  const { data, isPending, isError, refetch } = useQuery(
    consoleQuery.apps.byAppId.workflowRuns.byRunId.nodeExecutions.byNodeExecutionId.children.get.queryOptions(
      {
        input: {
          params: {
            app_id: workflowRun.appId,
            run_id: workflowRun.runId,
            node_execution_id: node.node_execution_id ?? node.id,
          },
        },
        refetchInterval: isActive ? 2000 : false,
      },
    ),
  )

  // Refresh the persisted child executions when the live run finishes.
  useEffect(() => {
    if (!isActive) refetch().catch(noop)
  }, [isActive, refetch])

  return (
    <div className="bg-background-section-burn">
      <Button variant="ghost" className="w-full justify-start" onClick={onBack}>
        <span aria-hidden className="i-ri-arrow-left-line size-4" />
        {t(($) => $['singleRun.back'], { ns: 'workflow' })}
      </Button>
      <div className="px-4 py-2 system-sm-semibold text-text-primary">{node.title}</div>
      {isPending && (
        <div
          role="status"
          aria-label={t(($) => $.loading, { ns: 'common' })}
          className="pointer-events-none py-2"
        >
          {Array.from({ length: 4 }, (_, index) => (
            <div key={index} className="-mt-1.5 px-2 py-1">
              <div className={tracingItemClassName}>
                <div className={cn(tracingItemHeaderClassName, 'ps-6.5')}>
                  <Skeleton className="me-2 size-5 rounded-md" />
                  <SkeletonText className="w-32 system-sm-semibold-uppercase" />
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
      {isError && (
        <div role="alert" className="space-y-2 px-4 py-2 text-text-destructive">
          <div>{t(($) => $['api.actionFailed'], { ns: 'common' })}</div>
          <Button onClick={() => refetch().catch(noop)}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {data && !data.data.length && (
        <div className="px-4 py-2 text-text-tertiary">{t(($) => $.noData, { ns: 'common' })}</div>
      )}
      {/* Child executions belong to a separate workflow graph with its own node IDs. */}
      <AgentInputTruncationContext
        value={resolveParentNodeTitle ? resolveUnknownNodeTitle : undefined}
      >
        {/* The legacy renderer also types optional live-event fields as required. */}
        {data && renderTracingPanel({ list: data.data as unknown as NodeTracing[] })}
      </AgentInputTruncationContext>
    </div>
  )
}
