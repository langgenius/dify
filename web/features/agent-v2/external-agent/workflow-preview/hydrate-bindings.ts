import type { Node } from '@/app/components/workflow/types'
import { safe } from '@orpc/client'
import { consoleClient } from '@/service/console'
import { asRecord } from '../model'
import { isExternalAgentWorkflowBinding, isExternalAgentWorkflowPreviewData } from './types'

export async function hydratePendingExternalAgentBindings(
  appId: string,
  savedNodes: Node[],
  getCurrentGraph: () => { nodes: Node[]; setNodes: (nodes: Node[]) => void } | undefined,
) {
  const pendingIds = new Set(
    savedNodes
      .filter(
        (node) =>
          isExternalAgentWorkflowPreviewData(node.data) &&
          node.data.agent_binding?.agent_id &&
          !node.data.agent_binding.binding_epoch,
      )
      .map((node) => node.id),
  )
  if (!pendingIds.size) return

  const [error, draft] = await safe(
    consoleClient.apps.byAppId.workflows.draft.get({ params: { app_id: appId } }),
  )
  if (error || !Array.isArray(draft.graph.nodes)) return
  const current = getCurrentGraph()
  if (!current) return

  const serverBindings = new Map(
    draft.graph.nodes.map((value) => {
      const node = asRecord(value)
      return [node.id, asRecord(node.data).agent_binding]
    }),
  )
  let hydrated = false
  const nodes = current.nodes.map((node) => {
    if (!pendingIds.has(node.id) || !isExternalAgentWorkflowPreviewData(node.data)) return node
    const binding = serverBindings.get(node.id)
    if (
      !isExternalAgentWorkflowBinding(binding) ||
      !binding.binding_epoch ||
      binding.agent_id !== node.data.agent_binding?.agent_id ||
      node.data.agent_binding?.binding_epoch
    )
      return node
    hydrated = true
    return { ...node, data: { ...node.data, agent_binding: binding } }
  })
  if (hydrated) current.setNodes(nodes)
}
