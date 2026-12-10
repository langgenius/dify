import type { AgentLogItem } from '@/types/workflow'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

type ToolCallsTriggerProps = {
  toolCalls: AgentLogItem[]
  onShowToolCalls: () => void
}

export function ToolCallsTrigger({ toolCalls, onShowToolCalls }: ToolCallsTriggerProps) {
  const { t } = useTranslation(['agentV2'])
  const notExecuted = toolCalls.filter((toolCall) => toolCall.status === 'not_executed').length

  return (
    <Button
      className="mb-1 flex w-full justify-between"
      variant="tertiary"
      onClick={(e) => {
        e.stopPropagation()
        e.nativeEvent.stopImmediatePropagation()
        onShowToolCalls()
      }}
    >
      <span className="flex min-w-0 items-center gap-1">
        <span aria-hidden className="i-ri-hammer-line size-4 shrink-0" />
        {t(($) => $['toolCalls.title'], { ns: 'agentV2' })}
        <Badge size="xs">{toolCalls.length}</Badge>
      </span>
      <span className="flex shrink-0 items-center gap-1">
        {notExecuted > 0 && (
          <span className="system-sm-regular text-text-tertiary">
            {t(($) => $['toolCalls.notExecutedCount'], { ns: 'agentV2', count: notExecuted })}
          </span>
        )}
        <span aria-hidden className="i-ri-arrow-right-line size-4" />
      </span>
    </Button>
  )
}
