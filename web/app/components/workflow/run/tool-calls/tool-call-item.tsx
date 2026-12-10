import type { ToolCallData } from './tool-calls'
import type { AgentLogItem } from '@/types/workflow'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { useTranslation } from 'react-i18next'
import BlockIcon from '@/app/components/workflow/block-icon'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import StatusContainer from '@/app/components/workflow/run/status-container'
import { BlockEnum } from '@/app/components/workflow/types'
import LargeDataAlert from '@/app/components/workflow/variable-inspect/large-data-alert'
import { getToolCallData, isToolCallRunning } from './tool-calls'

const parseToolValue = (text: string): string | object => {
  if (!/^\s*[[{]/.test(text)) return text
  try {
    return JSON.parse(text) as object
  } catch {
    return text
  }
}

function ToolValue({
  title,
  value,
  truncated,
}: {
  title: string
  value: string
  truncated: boolean
}) {
  const { t } = useTranslation(['agentV2'])
  if (truncated && !value) {
    return (
      <div className="rounded-lg bg-components-input-bg-normal px-3 pt-2 pb-2.5">
        <div className="system-xs-semibold-uppercase text-text-secondary">{title}</div>
        <div className="mt-1 system-xs-regular text-text-tertiary">
          {t(($) => $['toolCalls.notSaved'], { ns: 'agentV2' })}
        </div>
      </div>
    )
  }
  const parsed = parseToolValue(value)
  return (
    <CodeEditor
      readOnly
      title={<div className="uppercase">{title}</div>}
      language={CodeLanguage.json}
      value={parsed}
      isJSONStringifyBeauty={typeof parsed === 'object'}
      footer={truncated && <LargeDataAlert textHasNoExport className="mx-1 mt-2 mb-1" />}
    />
  )
}

function ToolCallStatus({
  toolCall,
  status,
  data,
}: {
  toolCall: AgentLogItem
  status: string
  data: ToolCallData
}) {
  const { t } = useTranslation(['agentV2', 'workflow'])
  const elapsedTime = toolCall.metadata?.elapsed_time

  if (isToolCallRunning(status)) {
    return (
      <span className="ms-2 flex shrink-0 items-center">
        <span className="sr-only">{t(($) => $['common.running'], { ns: 'workflow' })}</span>
        <SpinnerIcon />
      </span>
    )
  }
  if (status === 'not_executed') {
    const limitReached = data.call_limit?.reason === 'call_limit_reached' ? data.call_limit : null
    return (
      <span className="ms-2 flex shrink-0 items-center gap-2 system-xs-regular">
        <span className="text-text-warning">
          {t(($) => $['toolCallLimit.notExecuted'], { ns: 'agentV2' })}
        </span>
        {limitReached && (
          <span className="text-text-tertiary">
            {t(($) => $['toolCallLimit.used'], {
              ns: 'agentV2',
              count: limitReached.limit,
              used: limitReached.used,
              limit: limitReached.limit,
            })}
          </span>
        )}
      </span>
    )
  }
  if (status === 'cancelled') {
    return (
      <span className="ms-2 flex shrink-0 items-center gap-2 system-xs-regular text-text-tertiary">
        {t(($) => $['toolCalls.stopUnconfirmed'], { ns: 'agentV2' })}
        <span aria-hidden className="i-ri-alert-fill size-4 text-text-warning-secondary" />
      </span>
    )
  }
  return (
    <span className="ms-2 flex shrink-0 items-center gap-2 system-xs-regular text-text-tertiary">
      {elapsedTime !== undefined && `${elapsedTime.toFixed(3)} s`}
      {status === 'failed' && (
        <>
          <span className="sr-only">
            {t(($) => $['tracing.status.failed'], { ns: 'workflow' })}
          </span>
          <span aria-hidden className="i-ri-error-warning-fill size-3.5 text-text-destructive" />
        </>
      )}
      {status === 'succeeded' && (
        <>
          <span className="sr-only">
            {t(($) => $['tracing.status.succeeded'], { ns: 'workflow' })}
          </span>
          <span aria-hidden className="i-ri-checkbox-circle-fill size-3.5 text-text-success" />
        </>
      )}
    </span>
  )
}

function ToolCallNote({ status, data }: { status: string; data: ToolCallData }) {
  const { t } = useTranslation(['agentV2'])
  const callLimit = data.call_limit
  const usage = callLimit && {
    ns: 'agentV2' as const,
    count: callLimit.limit,
    used: callLimit.used,
    limit: callLimit.limit,
  }
  let note = usage ? t(($) => $['toolCalls.usedInRun'], usage) : ''
  if (status === 'not_executed') {
    note =
      callLimit?.reason === 'call_limit_reached'
        ? t(($) => $['toolCallLimit.reached'], { ns: 'agentV2', limit: callLimit.limit })
        : t(($) => $['toolCalls.duplicate'], { ns: 'agentV2' })
  } else if (status === 'cancelled') {
    note = usage
      ? t(($) => $['toolCalls.cancelledWithUsage'], usage)
      : t(($) => $['toolCalls.cancelled'], { ns: 'agentV2' })
  }
  if (!note) return null
  return <p className="px-3 py-1.5 system-xs-regular text-text-tertiary">{note}</p>
}

type ToolCallItemProps = {
  toolCall: AgentLogItem
  /** A call still open when its node has stopped will never report a result. */
  nodeRunning: boolean
}

export function ToolCallItem({ toolCall, nodeRunning }: ToolCallItemProps) {
  const { t } = useTranslation(['tools'])
  const data = getToolCallData(toolCall)
  const status = !nodeRunning && isToolCallRunning(toolCall.status) ? 'cancelled' : toolCall.status
  const showResponse = status === 'succeeded'

  return (
    <Collapsible className="group rounded-[10px] border border-components-panel-border bg-background-default shadow-xs transition-shadow hover:shadow-md">
      <CollapsibleTrigger className="group/trigger flex w-full items-center rounded-[10px] py-1.5 ps-1 pe-3 text-start focus-visible:-outline-offset-2">
        <span
          aria-hidden
          className="me-1 i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary transition-transform group-hover:text-text-tertiary group-data-panel-open/trigger:rotate-90 motion-reduce:transition-none"
        />
        <BlockIcon
          className="me-2 shrink-0"
          type={BlockEnum.Tool}
          toolIcon={toolCall.metadata?.icon}
        />
        <span className="min-w-0 grow truncate system-xs-semibold-uppercase text-text-secondary">
          {toolCall.label}
        </span>
        <ToolCallStatus toolCall={toolCall} status={status} data={data} />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <div className="flex flex-col gap-1 px-1 pb-1">
          {status === 'failed' && !!toolCall.error && (
            <StatusContainer status="failed">{toolCall.error}</StatusContainer>
          )}
          {(!!data.tool_input || data.tool_input_truncated) && (
            <ToolValue
              title={t(($) => $['thought.requestTitle'], { ns: 'tools' })}
              value={data.tool_input}
              truncated={data.tool_input_truncated}
            />
          )}
          {showResponse && (
            <ToolValue
              title={t(($) => $['thought.responseTitle'], { ns: 'tools' })}
              value={data.tool_output}
              truncated={data.tool_output_truncated}
            />
          )}
          <ToolCallNote status={status} data={data} />
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
