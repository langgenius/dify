import type { AgentLogItem } from '@/types/workflow'
import { Badge } from '@langgenius/dify-ui/badge'
import { useTranslation } from 'react-i18next'
import { LogSubItemTrigger } from '../log-sub-item-trigger'

type ToolCallsTriggerProps = {
  toolCalls: AgentLogItem[]
  onShowToolCalls: () => void
}

export function ToolCallsTrigger({ toolCalls, onShowToolCalls }: ToolCallsTriggerProps) {
  const { t } = useTranslation(['agentV2'])
  const notExecuted = toolCalls.filter((toolCall) => toolCall.status === 'not_executed').length

  return (
    <LogSubItemTrigger
      icon="i-ri-hammer-line"
      meta={
        notExecuted > 0
          ? t(($) => $['toolCalls.notExecutedCount'], { ns: 'agentV2', count: notExecuted })
          : undefined
      }
      onClick={(e) => {
        e.stopPropagation()
        e.nativeEvent.stopImmediatePropagation()
        onShowToolCalls()
      }}
    >
      {t(($) => $['toolCalls.title'], { ns: 'agentV2' })}
      <Badge size="xs">{toolCalls.length}</Badge>
    </LogSubItemTrigger>
  )
}
