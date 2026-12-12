import type { NodeTracing } from '@/types/workflow'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import BlockIcon from '@/app/components/workflow/block-icon'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { ToolCallItem } from './tool-call-item'
import { getToolCalls, isToolCallHistoryPartial } from './tool-calls'

type ToolCallsPanelProps = {
  nodeInfo: NodeTracing
  onBack: () => void
}

export function ToolCallsPanel({ nodeInfo, onBack }: ToolCallsPanelProps) {
  const { t } = useTranslation(['runLog', 'agentV2'])
  const toolCalls = getToolCalls(nodeInfo)

  return (
    <div
      role="presentation"
      onClick={(e) => {
        e.stopPropagation()
        e.nativeEvent.stopImmediatePropagation()
      }}
    >
      <div className="ps-3 pe-4 pt-3">
        <Button
          size="small"
          variant="ghost"
          className="px-1.25 system-xs-medium-uppercase text-text-tertiary"
          onClick={onBack}
        >
          <span aria-hidden className="i-ri-arrow-left-line size-3.5" />
          {t(($) => $.tracing, { ns: 'runLog' })}
        </Button>
      </div>
      <h3 className="flex items-center gap-2 px-4 pt-4 system-md-semibold-uppercase text-text-primary">
        <BlockIcon className="shrink-0" type={nodeInfo.node_type} />
        <span className="min-w-0 truncate">{nodeInfo.title}</span>
      </h3>
      <div className="flex flex-col gap-2 p-2">
        {toolCalls.map((toolCall) => (
          <ToolCallItem
            key={toolCall.message_id}
            toolCall={toolCall}
            nodeRunning={
              nodeInfo.status === NodeRunningStatus.Running ||
              nodeInfo.status === NodeRunningStatus.Paused
            }
          />
        ))}
      </div>
      {isToolCallHistoryPartial(nodeInfo) && (
        <p className="px-4 pb-2 system-xs-regular text-text-tertiary">
          {t(($) => $['toolCalls.partialHistory'], { ns: 'agentV2' })}
        </p>
      )}
    </div>
  )
}
