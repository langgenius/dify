import type { AgentLogItemWithChildren, NodeTracing } from '@/types/workflow'
import { useTranslation } from 'react-i18next'
import { BlockEnum } from '@/app/components/workflow/types'
import LargeDataAlert from '@/app/components/workflow/variable-inspect/large-data-alert'
import { ActionLogCount } from './agent-log-item'

type AgentLogTriggerProps = {
  nodeInfo: NodeTracing
  onShowAgentOrToolLog?: (detail?: AgentLogItemWithChildren) => void
}
export function AgentLogTrigger({ nodeInfo, onShowAgentOrToolLog }: AgentLogTriggerProps) {
  const { t } = useTranslation(['runLog', 'workflowAgent', 'workflowDebug'])
  const { agentLog, execution_metadata } = nodeInfo
  const agentStrategy = execution_metadata?.tool_info?.agent_strategy
  const rawLog = execution_metadata?.agent_log
  const history = Array.isArray(rawLog) ? undefined : rawLog
  if (!onShowAgentOrToolLog) return null
  if (!agentLog?.length) {
    return history?.action_logs_truncated && !history.action_logs?.length ? (
      <LargeDataAlert textHasNoExport />
    ) : null
  }

  const isAgentV2 = nodeInfo.node_type === BlockEnum.AgentV2 || !!history?.action_logs

  return (
    <button
      type="button"
      className="w-full rounded-[10px] bg-components-button-tertiary-bg text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      onClick={() => {
        onShowAgentOrToolLog({
          message_id: nodeInfo.id,
          children: agentLog,
        } as AgentLogItemWithChildren)
      }}
    >
      <div className="flex items-center px-3 pt-2 system-2xs-medium-uppercase text-text-tertiary">
        {t(($) => $['nodes.agent.strategy.label'], { ns: 'workflowAgent' })}
      </div>
      <div className="flex items-center ps-3 pe-2 pt-1 pb-1.5">
        {isAgentV2 ? (
          <div className="grow system-xs-medium text-text-secondary">
            <ActionLogCount count={agentLog.length} />
            {history?.action_logs_truncated && (
              <div className="system-xs-regular text-text-tertiary">
                {t(($) => $['debug.variableInspect.largeDataNoExport'], { ns: 'workflowDebug' })}
              </div>
            )}
          </div>
        ) : agentStrategy ? (
          <div className="grow system-xs-medium text-text-secondary">{agentStrategy}</div>
        ) : (
          <div className="grow" />
        )}
        <div className="flex shrink-0 items-center px-px system-xs-regular-uppercase text-text-tertiary">
          {t(($) => $.detail, { ns: 'runLog' })}
          <span aria-hidden className="ms-0.5 i-ri-arrow-right-line size-3.5" />
        </div>
      </div>
    </button>
  )
}
