import type { Node } from '../types'
import { BlockEnum, isTriggerNode } from '../types'

/**
 * Get the workflow entry node
 * Priority: trigger nodes > start node
 */
export function getWorkflowEntryNode(nodes: Node[]): Node | undefined {
  const triggerNode = nodes.find((node) => isTriggerNode(node.data.type))
  if (triggerNode) return triggerNode

  return nodes.find((node) => node.data.type === BlockEnum.Start)
}

/**
 * Check if workflow is in trigger mode
 */
export function isTriggerWorkflow(nodes: Node[]): boolean {
  return nodes.some((node) => isTriggerNode(node.data.type))
}
