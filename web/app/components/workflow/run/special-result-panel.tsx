import type { ReactNode } from 'react'
import type { ExternalTraceRun } from './external-trace-row'
import type { TracingPanelProps } from './tracing-panel'
import type {
  AgentLogItemWithChildren,
  IterationDurationMap,
  LoopDurationMap,
  LoopVariableMap,
  NodeTracing,
} from '@/types/workflow'
import AgentResultPanel from './agent-log/agent-result-panel'
import IterationResultPanel from './iteration-log/iteration-result-panel'
import LoopResultPanel from './loop-log/loop-result-panel'
import RetryResultPanel from './retry-log/retry-result-panel'

export type SpecialResultPanelProps = {
  showRetryDetail?: boolean
  setShowRetryDetailFalse?: () => void
  retryResultList?: NodeTracing[]

  showIteratingDetail?: boolean
  setShowIteratingDetailFalse?: () => void
  iterationResultList?: NodeTracing[][]
  iterationResultDurationMap?: IterationDurationMap

  showLoopingDetail?: boolean
  setShowLoopingDetailFalse?: () => void
  loopResultList?: NodeTracing[][]
  loopResultDurationMap?: LoopDurationMap
  loopResultVariableMap?: LoopVariableMap

  agentOrToolLogItemStack?: AgentLogItemWithChildren[]
  agentOrToolLogListMap?: Record<string, AgentLogItemWithChildren[]>
  handleShowAgentOrToolLog?: (detail?: AgentLogItemWithChildren) => void
  externalTraceRun?: ExternalTraceRun
  renderTracingPanel?: (props: TracingPanelProps) => ReactNode
}
const SpecialResultPanel = ({
  showRetryDetail,
  setShowRetryDetailFalse,
  retryResultList,

  showIteratingDetail,
  setShowIteratingDetailFalse,
  iterationResultList,
  iterationResultDurationMap,

  showLoopingDetail,
  setShowLoopingDetailFalse,
  loopResultList,
  loopResultDurationMap,
  loopResultVariableMap,

  agentOrToolLogItemStack,
  agentOrToolLogListMap,
  handleShowAgentOrToolLog,
  externalTraceRun,
  renderTracingPanel,
}: SpecialResultPanelProps) => {
  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Isolates retry/iteration detail panel clicks from enclosing tracing cards.
    <div
      onClick={(e) => {
        e.stopPropagation()
        e.nativeEvent.stopImmediatePropagation()
      }}
    >
      {!!showRetryDetail && !!retryResultList?.length && setShowRetryDetailFalse && (
        <RetryResultPanel list={retryResultList} onBack={setShowRetryDetailFalse} />
      )}
      {showIteratingDetail && !!iterationResultList?.length && setShowIteratingDetailFalse && (
        <IterationResultPanel
          list={iterationResultList}
          onBack={setShowIteratingDetailFalse}
          iterDurationMap={iterationResultDurationMap}
          externalTraceRun={externalTraceRun}
          renderTracingPanel={renderTracingPanel}
        />
      )}
      {showLoopingDetail && !!loopResultList?.length && setShowLoopingDetailFalse && (
        <LoopResultPanel
          list={loopResultList}
          onBack={setShowLoopingDetailFalse}
          loopDurationMap={loopResultDurationMap}
          loopVariableMap={loopResultVariableMap}
          externalTraceRun={externalTraceRun}
          renderTracingPanel={renderTracingPanel}
        />
      )}
      {!!agentOrToolLogItemStack?.length && agentOrToolLogListMap && handleShowAgentOrToolLog && (
        <AgentResultPanel
          agentOrToolLogItemStack={agentOrToolLogItemStack}
          agentOrToolLogListMap={agentOrToolLogListMap}
          onShowAgentOrToolLog={handleShowAgentOrToolLog}
        />
      )}
    </div>
  )
}

export default SpecialResultPanel
