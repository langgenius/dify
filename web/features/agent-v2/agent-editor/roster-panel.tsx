import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import { consoleQuery } from '@/service/console'
import { retryUnlessRefused } from '@/service/prefetch-query'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { AgentConfigurationPanel } from './configuration'
import { useAgentEditorModel } from './model'

type AgentRosterConfigurationPanelProps = {
  appId?: string
  agentId?: string
  nodeId: string
  open: boolean
}

export function AgentRosterConfigurationPanel(props: AgentRosterConfigurationPanelProps) {
  const { appId, agentId, nodeId, open } = props
  const { t } = useTranslation(['agentRoster', 'common'])
  const workflow = useQuery(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryOptions({
      input: open && appId && agentId ? { params: { app_id: appId, node_id: nodeId } } : skipToken,
      staleTime: 0,
      retry: retryUnlessRefused,
      meta: { errorToast: false },
    }),
  )
  const roster = useQuery(
    consoleQuery.agent.byAgentId.composer.get.queryOptions({
      input: open && !appId && agentId ? { params: { agent_id: agentId } } : skipToken,
      retry: retryUnlessRefused,
      meta: { errorToast: false },
    }),
  )
  // A node can be rebound without changing its query key. Never show the previous binding.
  const query = appId ? workflow : roster
  const composerState = appId
    ? workflow.data?.binding?.binding_type === 'roster_agent' &&
      workflow.data.binding.agent_id === agentId
      ? workflow.data
      : undefined
    : roster.data
  const agentSoulConfig = composerState?.agent_soul
  const activeConfigSnapshot = composerState?.active_config_snapshot
  const errorMessage = useRequestErrorMessage(
    query.error,
    t(($) => $['api.actionFailed'], { ns: 'common' }),
  )
  const bindingMismatch = !composerState && query.data && !query.isFetching

  if (!agentId || !agentSoulConfig) {
    return (
      <div className="flex h-full min-h-80 flex-col items-center justify-center gap-3 bg-components-panel-bg">
        {query.isError || bindingMismatch ? (
          <>
            <p role="alert" className="px-4 text-center system-sm-regular text-text-tertiary">
              {query.isError ? errorMessage : t(($) => $['roster.loadingError'])}
            </p>
            <Button size="sm" loading={query.isFetching} onClick={() => void query.refetch()}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </>
        ) : (
          <LoadingPlaceholder className="h-full" />
        )}
      </div>
    )
  }

  const composerSessionKey = `${agentId ?? nodeId}:${activeConfigSnapshot?.id ?? 'draft'}`

  return (
    <AgentComposerProvider
      key={composerSessionKey}
      initialDraft={agentSoulConfigToFormState(agentSoulConfig)}
    >
      <AgentRosterConfigurationContent
        agentId={agentId}
        appId={appId}
        nodeId={nodeId}
        agentName={composerState.agent?.name}
        soul={agentSoulConfig}
      />
    </AgentComposerProvider>
  )
}

function AgentRosterConfigurationContent({
  agentId,
  appId,
  nodeId,
  agentName,
  soul,
}: {
  agentId: string
  appId?: string
  nodeId: string
  agentName?: string | null
  soul: AgentSoulConfig
}) {
  const { currentModel, setConfigureModel } = useAgentEditorModel()

  return (
    <AgentConfigurationPanel
      agentId={agentId}
      agentName={agentName}
      appId={appId}
      nodeId={nodeId}
      callAgents={
        appId
          ? {
              candidates: soul.call_agents ?? [],
              allowTemporaryAgents: soul.allow_temporary_agents,
              canReadReferences: true,
            }
          : undefined
      }
      currentModel={currentModel}
      readOnly
      showHeader={false}
      showPublishBar={false}
      className="h-full max-w-none min-w-0 flex-none rounded-none border-0"
      onSelectModel={setConfigureModel}
    />
  )
}
