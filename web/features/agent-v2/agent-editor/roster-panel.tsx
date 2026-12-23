'use client'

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
  agentId?: string
  nodeId: string
  open: boolean
}

export function AgentRosterConfigurationPanel(props: AgentRosterConfigurationPanelProps) {
  const { agentId, nodeId, open } = props
  const { t } = useTranslation(['common'])
  const rosterComposerQuery = useQuery(
    consoleQuery.agent.byAgentId.composer.get.queryOptions({
      input:
        open && agentId
          ? {
              params: {
                agent_id: agentId,
              },
            }
          : skipToken,
      retry: retryUnlessRefused,
      meta: { errorToast: false },
    }),
  )
  const errorMessage = useRequestErrorMessage(
    rosterComposerQuery.error,
    t(($) => $['api.actionFailed']),
  )
  const composerState = rosterComposerQuery.data
  const agentSoulConfig = composerState?.agent_soul
  const activeConfigSnapshot =
    'active_config_snapshot' in (composerState ?? {})
      ? composerState?.active_config_snapshot
      : undefined

  if (!agentId || !agentSoulConfig) {
    return (
      <div className="flex h-full min-h-80 flex-col items-center justify-center gap-3 bg-components-panel-bg">
        {rosterComposerQuery.isError ? (
          <>
            <p role="alert" className="px-4 text-center system-sm-regular text-text-tertiary">
              {errorMessage}
            </p>
            <Button
              size="sm"
              loading={rosterComposerQuery.isFetching}
              onClick={() => void rosterComposerQuery.refetch()}
            >
              {t(($) => $['operation.retry'])}
            </Button>
          </>
        ) : (
          <LoadingPlaceholder className="h-full" />
        )}
      </div>
    )
  }

  const initialAgentSoulConfig = agentSoulConfig as AgentSoulConfig
  const composerSessionKey = `${agentId ?? nodeId}:${activeConfigSnapshot?.id ?? 'draft'}`

  return (
    <AgentComposerProvider
      key={composerSessionKey}
      initialDraft={agentSoulConfigToFormState(initialAgentSoulConfig)}
    >
      <AgentRosterConfigurationContent agentId={agentId} composerState={composerState} />
    </AgentComposerProvider>
  )
}

function AgentRosterConfigurationContent({
  agentId,
  composerState,
}: {
  agentId: string
  composerState?: {
    agent?: {
      name?: string | null
    } | null
  }
}) {
  const { currentModel, setConfigureModel } = useAgentEditorModel()

  return (
    <AgentConfigurationPanel
      agentId={agentId}
      agentName={composerState?.agent?.name}
      currentModel={currentModel}
      readOnly
      showHeader={false}
      showPublishBar={false}
      className="h-full max-w-none min-w-0 flex-none rounded-none border-0"
      onSelectModel={setConfigureModel}
    />
  )
}
