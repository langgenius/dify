import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { ExternalAgentWorkflowPreviewNodeData } from './types'
import type { AgentOutputTypeOptionValue } from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import type {
  AgentBinding,
  AgentRosterNodeData,
} from '@/app/components/workflow/block-selector/types'
import {
  createDialogHandle,
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useStore as useReactFlowStore } from 'reactflow'
import {
  createAgentOutputConfig,
  replaceAgentOutputName,
} from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useEdgesInteractions } from '@/app/components/workflow/hooks/use-edges-interactions'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useNodesReadOnly, useWorkflow } from '@/app/components/workflow/hooks/use-workflow'
import {
  useWorkflowHistory,
  WorkflowHistoryEvent,
} from '@/app/components/workflow/hooks/use-workflow-history'
import { ErrorHandleTypeEnum } from '@/app/components/workflow/nodes/_base/components/error-handle/types'
import { mergeDefaultValue } from '@/app/components/workflow/nodes/_base/components/error-handle/utils'
import { AgentOutputVariables } from '@/app/components/workflow/nodes/agent-v2/components/agent-output-variables'
import { OutputEditCard } from '@/app/components/workflow/nodes/agent-v2/components/agent-output-variables/edit-card'
import { createDraft } from '@/app/components/workflow/nodes/agent-v2/components/agent-output-variables/utils'
import { useCreateInlineAgentBinding } from '@/app/components/workflow/nodes/agent-v2/hooks'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { toExternalAgentOverview } from '../model'
import { ExternalAgentField } from './agent-field'
import { externalAgentDefaultWaitLimit, getExternalAgentDeclaredOutputs } from './defaults'
import { ExternalAgentTaskField } from './task-field'
import { isExternalAgentWorkflowPreviewData } from './types'
import { useExternalAgentBinding } from './use-agent-binding'
import { isExternalOutputDefaultValid } from './validation'
import { ExternalAgentWaitLimit } from './wait-limit'

const externalReservedOutputNames: ReadonlySet<string> = new Set()
type PreviewUpdate =
  | Partial<ExternalAgentWorkflowPreviewNodeData>
  | ((
      current: ExternalAgentWorkflowPreviewNodeData,
    ) => Partial<ExternalAgentWorkflowPreviewNodeData>)

export function ExternalAgentWorkflowPreviewPanel({
  id,
  data,
}: {
  id: string
  data: ExternalAgentWorkflowPreviewNodeData
}) {
  const { t } = useTranslation(['agentRoster', 'workflowAgent'])
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { handleNodeDataUpdate, handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const { removeBranchEdges } = useEdgesInteractions()
  const { removeUsedVarInNodes } = useWorkflow()
  const { saveStateToHistory } = useWorkflowHistory()
  const { doSyncWorkflowDraft } = useNodesSyncDraft()
  const workflowStore = useWorkflowStore()
  const { createInlineAgentBinding } = useCreateInlineAgentBinding()
  const { nodesReadOnly } = useNodesReadOnly()
  const [outputEditor] = useState(() =>
    createDialogHandle<{ name: string; type: AgentOutputTypeOptionValue }>(),
  )
  const [isStartingFromScratch, setIsStartingFromScratch] = useState(false)
  const [hasStartFromScratchError, setHasStartFromScratchError] = useState(false)
  const agentId = data.agent_binding?.agent_id
  const agent = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: agentId ? { params: { agent_id: agentId } } : skipToken,
      select: toExternalAgentOverview,
    }),
  )
  const originalReference = data.agent_binding?.original_reference
  const originalAgentId = originalReference?.agent_id
  const originalWorkspaceId = originalReference?.workspace_id
  // A deleted Agent may still have an ID in the graph until the draft is saved.
  const isAgentMissing = isNotFoundError(agent.error)
  const missingAgentId = isAgentMissing ? agentId : undefined
  const matchingNodeCount = useReactFlowStore(({ nodeInternals }) => {
    if (
      (agentId && !missingAgentId) ||
      typeof originalAgentId !== 'string' ||
      !originalAgentId ||
      typeof originalWorkspaceId !== 'string' ||
      !originalWorkspaceId
    )
      return 0
    let count = 0
    for (const node of nodeInternals.values()) {
      if (node.id === id || !isExternalAgentWorkflowPreviewData(node.data)) continue
      const binding = node.data.agent_binding
      if (binding?.agent_id && binding.agent_id !== missingAgentId) continue
      if (
        binding?.original_reference?.agent_id === originalAgentId &&
        binding.original_reference.workspace_id === originalWorkspaceId
      )
        count += 1
    }
    return count
  })
  const { changeAgent, isChanging, hasError } = useExternalAgentBinding(id)
  const switchToDifyAgent = useCallback(
    (binding: AgentBinding, title?: string) => {
      removeUsedVarInNodes([id, 'error_type'])
      removeUsedVarInNodes([id, 'error_message'])
      removeBranchEdges(id, [ErrorHandleTypeEnum.failBranch])
      const changes = {
        agent_node_kind: 'dify_agent',
        agent_binding: binding,
        agent_declared_outputs: [],
        agent_output_routes: undefined,
        external_wait: undefined,
        error_strategy: undefined,
        default_value: undefined,
        retry_config: undefined,
        _targetBranches: [],
        _singleRunningStatus: undefined,
        _externalSingleRunExecutionId: undefined,
        _externalSingleRunCreatedAt: undefined,
        _isSingleRun: undefined,
        ...(title ? { title } : {}),
      }
      handleNodeDataUpdate({ id, data: changes })
      saveStateToHistory(WorkflowHistoryEvent.NodeChange)
    },
    [handleNodeDataUpdate, id, removeBranchEdges, removeUsedVarInNodes, saveStateToHistory],
  )
  const selectDifyAgent = useCallback(
    (agent: AgentRosterNodeData) => {
      switchToDifyAgent({ binding_type: 'roster_agent', agent_id: agent.id }, agent.name)
      void doSyncWorkflowDraft(true)
    },
    [doSyncWorkflowDraft, switchToDifyAgent],
  )
  const startFromScratch = useCallback(async () => {
    setIsStartingFromScratch(true)
    setHasStartFromScratchError(false)
    const { debouncedSyncWorkflowDraft, setOpenInlineAgentPanelNodeId } = workflowStore.getState()
    debouncedSyncWorkflowDraft.cancel?.()
    try {
      // Persist the external node before the composer replaces its binding.
      const saved = await doSyncWorkflowDraft(true)
      if (!saved?.hash) {
        setHasStartFromScratchError(true)
        return
      }
      await createInlineAgentBinding(id, {
        onError: () => setHasStartFromScratchError(true),
        onSuccess: (binding) => {
          switchToDifyAgent(binding)
          void doSyncWorkflowDraft(true)
          setOpenInlineAgentPanelNodeId(id)
        },
      })
    } catch {
      setHasStartFromScratchError(true)
    } finally {
      setIsStartingFromScratch(false)
    }
  }, [createInlineAgentBinding, doSyncWorkflowDraft, id, switchToDifyAgent, workflowStore])
  const task = data.agent_task ?? ''
  const outputs = getExternalAgentDeclaredOutputs(data.agent_declared_outputs)
  const update = useCallback(
    (patch: PreviewUpdate) => {
      const current = collaborativeWorkflow.getState().nodes.find((node) => node.id === id)
      if (!current || !isExternalAgentWorkflowPreviewData(current.data)) return
      let changes = typeof patch === 'function' ? patch(current.data) : patch
      if (changes.agent_declared_outputs !== undefined) {
        const previousOutputs = getExternalAgentDeclaredOutputs(current.data.agent_declared_outputs)
        const nextOutputs = getExternalAgentDeclaredOutputs(changes.agent_declared_outputs)
        const renamedOutputs =
          previousOutputs.length === nextOutputs.length
            ? previousOutputs.flatMap((output, index) =>
                output.name === nextOutputs[index]!.name
                  ? []
                  : [{ from: output.name, to: nextOutputs[index]!.name }],
              )
            : []
        const renamedOutput = renamedOutputs.length === 1 ? renamedOutputs[0] : undefined
        const currentTask = current.data.agent_task
        if (
          renamedOutput &&
          changes.agent_declared_outputs.length > 0 &&
          changes.agent_task === undefined &&
          currentTask
        ) {
          const agent_task = replaceAgentOutputName(
            currentTask,
            renamedOutput.from,
            renamedOutput.to,
          )
          if (agent_task !== currentTask) changes = { ...changes, agent_task }
        }
        if (current.data.error_strategy === ErrorHandleTypeEnum.defaultValue) {
          changes = {
            ...changes,
            default_value: mergeDefaultValue(
              { ...current.data, ...changes },
              current.data.default_value,
              renamedOutput,
            ),
          }
        }
      }
      handleNodeDataUpdateWithSyncDraft({
        id,
        data: changes,
      })
    },
    [id, collaborativeWorkflow, handleNodeDataUpdateWithSyncDraft],
  )

  function saveTaskOutput(name: string, output: DeclaredOutputConfig) {
    update((current) => {
      const currentOutputs = getExternalAgentDeclaredOutputs(current.agent_declared_outputs)
      if (currentOutputs.some((item) => item.name === name)) {
        return {
          agent_declared_outputs: currentOutputs.map((item) =>
            item.name === name ? output : item,
          ),
        }
      }

      // Imported tasks can reference a variable that has no declaration yet.
      return {
        agent_declared_outputs: [...currentOutputs, output],
        agent_task: replaceAgentOutputName(current.agent_task ?? '', name, output.name),
      }
    })
    outputEditor.close()
  }

  return (
    <>
      <ExternalAgentField
        binding={data.agent_binding}
        overview={agent.data}
        isAgentMissing={isAgentMissing}
        matchingNodeCount={matchingNodeCount}
        isChanging={isChanging || isStartingFromScratch}
        hasError={hasError || hasStartFromScratchError}
        readOnly={nodesReadOnly}
        onChange={(selectedAgent, includeMatching) => {
          setHasStartFromScratchError(false)
          return changeAgent(selectedAgent, {
            includeMatching,
            previousName: agent.data?.agent.name,
          })
        }}
        onSelectDify={selectDifyAgent}
        onStartFromScratch={() => void startFromScratch()}
      />
      {agent.isError && !isAgentMissing && (
        <p role="status" className="px-4 py-2 system-xs-regular text-text-tertiary">
          {t(($) => $['external.workflow.detailUnavailable'])}
        </p>
      )}
      <ExternalAgentTaskField
        id={id}
        inputModes={agent.data?.inputModes}
        readOnly={nodesReadOnly}
        value={task}
        outputs={outputs}
        onChange={(agent_task) => update({ agent_task })}
        onEditOutput={
          nodesReadOnly ? undefined : (name, type) => outputEditor.openWithPayload({ name, type })
        }
        onOutputsChange={(agent_declared_outputs, agent_task) =>
          update({ agent_declared_outputs, ...(agent_task === undefined ? {} : { agent_task }) })
        }
      />
      {!nodesReadOnly && (
        <Dialog handle={outputEditor}>
          {({ payload }) => {
            if (!payload) return null
            const index = outputs.findIndex((output) => output.name === payload.name)
            const output = outputs[index] ?? createAgentOutputConfig(payload.name, payload.type)

            return (
              <DialogContent className="w-100">
                <DialogHeader>
                  <DialogTitle>
                    {t(($) => $['nodes.agent.outputVars.editorLabel'], { ns: 'workflowAgent' })}
                  </DialogTitle>
                </DialogHeader>
                <DialogBody>
                  <OutputEditCard
                    editingIndex={index >= 0 ? index : undefined}
                    existingOutputs={outputs}
                    isOutputDefaultValid={isExternalOutputDefaultValid}
                    reservedNames={externalReservedOutputNames}
                    state={{ draft: createDraft(output) }}
                    onCancel={() => outputEditor.close()}
                    onConfirm={(nextOutput) => saveTaskOutput(payload.name, nextOutput)}
                  />
                </DialogBody>
              </DialogContent>
            )
          }}
        </Dialog>
      )}
      <div className="border-b border-divider-subtle">
        <AgentOutputVariables
          disabled={nodesReadOnly}
          isOutputDefaultValid={isExternalOutputDefaultValid}
          reservedOutputNames={externalReservedOutputNames}
          outputs={outputs}
          onChange={(agent_declared_outputs) => update({ agent_declared_outputs })}
        />
      </div>
      <ExternalAgentWaitLimit
        disabled={nodesReadOnly}
        value={{ ...externalAgentDefaultWaitLimit, ...data.external_wait }}
        onChange={(changes) =>
          update((current) => ({
            external_wait: {
              ...externalAgentDefaultWaitLimit,
              ...current.external_wait,
              ...changes,
            },
          }))
        }
      />
    </>
  )
}
