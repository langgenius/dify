import type { ReactNode } from 'react'
import type { ExternalAgentCaptureSource } from './external-agent-capture-row'
import type { ExternalTraceSource } from './external-trace-row'
import type { AgentLogItemWithChildren, NodeTracing } from '@/types/workflow'
import { useTranslation } from 'react-i18next'
import PromptLayoutBar from '@/app/components/workflow/nodes/agent-loop/prompt-layout-bar'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import ErrorHandleTip from '@/app/components/workflow/nodes/_base/components/error-handle/error-handle-tip'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { hasRetryNode } from '@/app/components/workflow/utils/node'
import { ExternalAgentInvocationTraceDetails } from '@/features/agent-v2/external-agent/invocation-trace'
import LargeDataAlert from '../variable-inspect/large-data-alert'
import { AgentInputTruncationWarnings } from './agent-input-truncation-warnings'
import { AgentLogTrigger } from './agent-log/agent-log-trigger'
import { ExternalAgentCaptureRow } from './external-agent-capture-row'
import { ExternalTraceRow } from './external-trace-row'
import IterationLogTrigger from './iteration-log/iteration-log-trigger'
import LoopLogTrigger from './loop-log/loop-log-trigger'
import MetaData from './meta'
import RetryLogTrigger from './retry-log/retry-log-trigger'
import StatusPanel from './status'
import { getRunStatusPresentation } from './status-presentation'
import { useAgentInputTruncationWarnings } from './use-agent-input-truncation-warnings'

export type ResultPanelProps = {
  nodeInfo?: NodeTracing
  inputs?: string
  inputs_truncated?: boolean
  process_data?: string
  process_data_truncated?: boolean
  outputs?: string | Record<string, any>
  outputs_truncated?: boolean
  outputs_full_content?: {
    download_url: string
  }
  status: string
  error?: string
  elapsed_time?: number
  total_tokens?: number
  created_at?: number
  created_by?: string
  finished_at?: number
  steps?: number
  showSteps?: boolean
  exceptionCounts?: number
  execution_metadata?: any
  isListening?: boolean
  workflowRunId?: string
  externalTrace?: ExternalTraceSource
  externalInvocationId?: string
  external_wait?: boolean
  human_input_wait?: boolean
  liveExternalWait?: boolean
  externalAgentCaptureSource?: ExternalAgentCaptureSource
  onOpenTracingTab?: () => void
  afterStatus?: ReactNode
  handleShowIterationResultList?: (detail: NodeTracing[][], iterDurationMap: any) => void
  handleShowLoopResultList?: (detail: NodeTracing[][], loopDurationMap: any) => void
  onShowRetryDetail?: (detail: NodeTracing[]) => void
  handleShowAgentOrToolLog?: (detail?: AgentLogItemWithChildren) => void
}

const ResultPanel = ({
  nodeInfo,
  inputs,
  inputs_truncated,
  process_data,
  process_data_truncated,
  outputs,
  outputs_truncated,
  outputs_full_content,
  status,
  error,
  elapsed_time,
  total_tokens,
  created_at,
  created_by,
  steps,
  showSteps,
  exceptionCounts,
  execution_metadata,
  isListening = false,
  workflowRunId,
  externalTrace,
  externalInvocationId,
  external_wait,
  human_input_wait,
  liveExternalWait = true,
  externalAgentCaptureSource,
  onOpenTracingTab,
  afterStatus,
  handleShowIterationResultList,
  handleShowLoopResultList,
  onShowRetryDetail,
  handleShowAgentOrToolLog,
}: ResultPanelProps) => {
  const { t } = useTranslation(['workflow'])
  const inputTruncationWarnings = useAgentInputTruncationWarnings(nodeInfo, externalInvocationId)
  const isAgentLoopNode = nodeInfo?.node_type === BlockEnum.AgentLoop
  const promptLayoutSource = isAgentLoopNode
    ? {
        process_data: process_data ?? nodeInfo?.process_data,
        outputs: outputs ?? nodeInfo?.outputs,
      }
    : undefined
  const isIterationNode = nodeInfo?.node_type === BlockEnum.Iteration && !!nodeInfo?.details?.length
  const isLoopNode = nodeInfo?.node_type === BlockEnum.Loop && !!nodeInfo?.details?.length
  const isRetryNode = hasRetryNode(nodeInfo?.node_type) && !!nodeInfo?.retryDetail?.length
  const isAgentNode = nodeInfo?.node_type === BlockEnum.Agent && !!nodeInfo?.agentLog?.length
  const isToolNode = nodeInfo?.node_type === BlockEnum.Tool && !!nodeInfo?.agentLog?.length
  const isExternalWait = external_wait || (Boolean(externalInvocationId) && status === 'paused')
  const { displayStatus } = getRunStatusPresentation({
    status,
    externalWait: isExternalWait,
    humanInputWait: human_input_wait,
    liveExternalWait,
  })

  return (
    <div className="bg-components-panel-bg py-2">
      <div className="px-4 py-2">
        <StatusPanel
          status={status}
          time={elapsed_time}
          tokens={total_tokens}
          error={error}
          exceptionCounts={exceptionCounts}
          isListening={isListening}
          workflowRunId={workflowRunId}
          onOpenTracingTab={onOpenTracingTab}
          externalWait={isExternalWait}
          humanInputWait={human_input_wait}
          liveExternalWait={liveExternalWait}
          preserveUnknownTokens={Boolean(externalInvocationId)}
        />
      </div>
      <div className="flex flex-col gap-1 px-4">
        {promptLayoutSource && <PromptLayoutBar runResult={promptLayoutSource} />}
        {afterStatus}
        {isIterationNode && handleShowIterationResultList && (
          <IterationLogTrigger
            nodeInfo={nodeInfo}
            onShowIterationResultList={handleShowIterationResultList}
          />
        )}
        {isLoopNode && handleShowLoopResultList && (
          <LoopLogTrigger nodeInfo={nodeInfo} onShowLoopResultList={handleShowLoopResultList} />
        )}
        {isRetryNode && onShowRetryDetail && (
          <RetryLogTrigger nodeInfo={nodeInfo} onShowRetryResultList={onShowRetryDetail} />
        )}
        {(isAgentNode || isToolNode) && handleShowAgentOrToolLog && (
          <AgentLogTrigger nodeInfo={nodeInfo} onShowAgentOrToolLog={handleShowAgentOrToolLog} />
        )}
      </div>
      <div className="flex flex-col gap-2 px-4 py-2">
        {externalInvocationId && (
          <ExternalAgentInvocationTraceDetails
            key={externalInvocationId}
            invocationId={externalInvocationId}
          />
        )}
        <CodeEditor
          readOnly
          title={<div>{t(($) => $['common.input'], { ns: 'workflow' }).toLocaleUpperCase()}</div>}
          language={CodeLanguage.json}
          value={inputs}
          isJSONStringifyBeauty
          tip={
            inputTruncationWarnings && <AgentInputTruncationWarnings {...inputTruncationWarnings} />
          }
          footer={inputs_truncated && <LargeDataAlert textHasNoExport className="mx-1 mt-2 mb-1" />}
        />
        {process_data && (
          <CodeEditor
            readOnly
            showFileList
            title={
              <div>{t(($) => $['common.processData'], { ns: 'workflow' }).toLocaleUpperCase()}</div>
            }
            language={CodeLanguage.json}
            value={process_data}
            isJSONStringifyBeauty
            footer={
              process_data_truncated && (
                <LargeDataAlert textHasNoExport className="mx-1 mt-2 mb-1" />
              )
            }
          />
        )}
        {(outputs || displayStatus === 'running') && (
          <CodeEditor
            readOnly
            showFileList
            title={
              <div>{t(($) => $['common.output'], { ns: 'workflow' }).toLocaleUpperCase()}</div>
            }
            language={CodeLanguage.json}
            value={outputs}
            isJSONStringifyBeauty
            tip={<ErrorHandleTip type={execution_metadata?.error_strategy} />}
            footer={
              outputs_truncated && (
                <LargeDataAlert
                  textHasNoExport
                  downloadUrl={outputs_full_content?.download_url}
                  className="mx-1 mt-2 mb-1"
                />
              )
            }
          />
        )}
      </div>
      <div className="px-4 py-2">
        <div className="divider-subtle h-[0.5px]" />
      </div>
      <div className="px-4 py-2">
        <MetaData
          status={displayStatus}
          executor={created_by}
          startTime={created_at}
          time={elapsed_time}
          tokens={total_tokens}
          steps={steps}
          showSteps={showSteps}
          preserveUnknownTokens={Boolean(externalInvocationId)}
        >
          {externalTrace && <ExternalTraceRow source={externalTrace} />}
          {externalAgentCaptureSource && (
            <ExternalAgentCaptureRow
              key={`${externalAgentCaptureSource.appId}:${externalAgentCaptureSource.invocationId}`}
              source={externalAgentCaptureSource}
            />
          )}
        </MetaData>
      </div>
    </div>
  )
}

export default ResultPanel
