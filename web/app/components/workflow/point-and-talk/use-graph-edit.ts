import type { ResolvedFragmentPlan } from '@dify/contracts/api/console/apps/types.gen'
import type { XYPosition } from 'reactflow'
import type { Edge, Node, ToolWithProvider } from '../types'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { isChatflowAtom } from '../editor-resource/state'
import { useCollaborativeWorkflow } from '../hooks/use-collaborative-workflow'
import useInspectVarsCrud from '../hooks/use-inspect-vars-crud'
import { useNodesMetaData } from '../hooks/use-nodes-meta-data'
import { useNodesSyncDraft } from '../hooks/use-nodes-sync-draft'
import { useNodesReadOnly, useWorkflow } from '../hooks/use-workflow'
import { useWorkflowHistory, WorkflowHistoryEvent } from '../hooks/use-workflow-history'
import { ApplyError, stageFragment } from './fragment'

export function useGraphEdit(tools?: ToolWithProvider[]) {
  const { t } = useTranslation(['workflow'])
  const graph = useCollaborativeWorkflow()
  const { deleteNodeInspectorVars } = useInspectVarsCrud()
  const isChatflow = useAtomValue(isChatflowAtom)
  const { nodesMap, nodes: catalog } = useNodesMetaData()
  const available = catalog
    .map((node) => node.metaData.type)
    .filter((type) => !['start-placeholder', 'loop-start', 'iteration-start'].includes(type))
  const { validateGraphConnection } = useWorkflow()
  const { getNodesReadOnly } = useNodesReadOnly()
  const { saveStateToHistory } = useWorkflowHistory()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()

  function checkEditable() {
    if (getNodesReadOnly()) throw new ApplyError(t(($) => $['pointAndTalk.readOnly']))
  }
  function apply(
    result: { model: string; provider: string; plan: ResolvedFragmentPlan },
    point: XYPosition,
    original: { nodes: Node[]; edges: Edge[] },
    aliases: Map<string, string>,
    autoPlaced: Set<string>,
    final: boolean,
  ) {
    const current = graph.getState()
    let next: ReturnType<typeof stageFragment>
    checkEditable()
    try {
      next = stageFragment(current, result, {
        aliases,
        autoPlaced,
        originalNodes: original.nodes,
        originalEdges: original.edges,
        isChatflow,
        origin: point,
        tools: tools ?? [],
        defaults: nodesMap,
        available,
        validate: validateGraphConnection,
      })
    } catch (cause) {
      if (!final && cause instanceof ApplyError) return
      throw cause
    }
    commit(next)
    return next
  }

  function commit(next: ReturnType<typeof stageFragment>) {
    const current = graph.getState()
    if (!current.applyGraphEdit(next.nodes, next.edges))
      throw new ApplyError(t(($) => $['pointAndTalk.locked'], { ns: 'workflow' }))
    saveStateToHistory(WorkflowHistoryEvent.NodeChange)
    const survivors = new Set(next.nodes.map((n) => n.id))
    for (const node of current.nodes)
      if (!survivors.has(node.id)) void deleteNodeInspectorVars?.(node.id)
    void handleSyncWorkflowDraft()
  }

  return { graph, nodesMap, available, apply, commit, checkEditable }
}
