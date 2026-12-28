import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import { LogCellPlaceholder, LogCellText } from '@/features/logs/log-table'
import { LogSourceIcon } from './source-icon'

export function LogSourceCell({ source }: { source?: AgentLogConversationItemResponse['source'] }) {
  if (!source) return <LogCellPlaceholder />

  return (
    <div className="flex min-w-0 items-center gap-2">
      <LogSourceIcon source={source} />
      <LogCellText value={source.app_name} className="flex-1" />
    </div>
  )
}
