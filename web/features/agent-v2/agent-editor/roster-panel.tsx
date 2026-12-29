import type { ComponentProps } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import { useAgentACLCapabilities } from '@/features/agent-v2/permissions'
import { consoleQuery } from '@/service/console'
import { retryUnlessRefused } from '@/service/prefetch-query'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { AgentConfigurationPanel } from './configuration'
import { useAgentEditorModel } from './model'

type AgentRosterConfigurationPanelProps = {
  appId?: string
  history?: { permissionKeys: readonly string[] }
  agentId?: string
  nodeId: string
  open: boolean
}

export function AgentRosterConfigurationPanel(props: AgentRosterConfigurationPanelProps) {
  const { history, agentId, nodeId, open } = props
  // An older graph may bind this node ID to a different Agent than today's draft.
  const appId = history ? undefined : props.appId
  const capabilities = useAgentACLCapabilities(history?.permissionKeys)
  const { t } = useTranslation(['agentRoster', 'common', 'workflowAgent'])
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
  // The Agent composer may contain unpublished edits. Only display the linked
  // Agent's published configuration, just like the workflow composer does.
  const needsPublishedVersion = history && roster.data && !roster.data.active_config_is_published
  const versionId =
    needsPublishedVersion && capabilities.canReleaseAndVersion
      ? roster.data?.active_config_snapshot?.id
      : undefined
  const version = useQuery(
    consoleQuery.agent.byAgentId.versions.byVersionId.get.queryOptions({
      input:
        open && agentId && versionId
          ? { params: { agent_id: agentId, version_id: versionId } }
          : skipToken,
      retry: retryUnlessRefused,
      meta: { errorToast: false },
    }),
  )
  // A node can be rebound without changing its query key. Never show the previous binding.
  const query = versionId ? version : appId ? workflow : roster
  const composerState = appId
    ? workflow.data?.binding?.binding_type === 'roster_agent' &&
      workflow.data.binding.agent_id === agentId
      ? workflow.data
      : undefined
    : roster.data
  const agentSoulConfig = needsPublishedVersion
    ? version.data?.config_snapshot
    : composerState?.agent_soul
  const activeConfigSnapshot = composerState?.active_config_snapshot
  const errorMessage = useRequestErrorMessage(
    query.error,
    t(($) => $['api.actionFailed'], { ns: 'common' }),
  )
  const unavailable = !agentSoulConfig && query.data && !query.isFetching
  const versionUnavailable = needsPublishedVersion && !versionId

  if (!agentId || !composerState || !agentSoulConfig) {
    return (
      <div className="flex h-full min-h-80 flex-col items-center justify-center gap-3 bg-components-panel-bg">
        {versionUnavailable ? (
          <p role="alert" className="px-4 text-center system-sm-regular text-text-tertiary">
            {t(($) => $['nodes.agent.roster.unavailable'], { ns: 'workflowAgent' })}
          </p>
        ) : query.isError || unavailable ? (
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
        selectedVersionSnapshot={history ? activeConfigSnapshot : undefined}
        nodeId={nodeId}
        agentName={composerState.agent?.name}
        callAgents={
          props.appId
            ? {
                candidates: agentSoulConfig.call_agents ?? [],
                allowTemporaryAgents: agentSoulConfig.allow_temporary_agents,
                canReadReferences: !history || capabilities.canEdit,
              }
            : undefined
        }
      />
    </AgentComposerProvider>
  )
}

function AgentRosterConfigurationContent(
  props: Pick<
    ComponentProps<typeof AgentConfigurationPanel>,
    'agentId' | 'agentName' | 'appId' | 'nodeId' | 'selectedVersionSnapshot' | 'callAgents'
  >,
) {
  const { currentModel, setConfigureModel } = useAgentEditorModel()

  return (
    <AgentConfigurationPanel
      {...props}
      currentModel={currentModel}
      readOnly
      showHeader={false}
      showPublishBar={false}
      className="h-full max-w-none min-w-0 flex-none rounded-none border-0"
      onSelectModel={setConfigureModel}
    />
  )
}
