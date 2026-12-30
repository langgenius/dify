import type { ReactNode } from 'react'
import type { CommonNodeType } from '../types'
import { useReactFlow } from 'reactflow'
import { AgentInputTruncationContext } from './agent-input-truncation-context'

export function AgentInputTruncationCanvasScope({
  children,
  enabled = true,
}: {
  children: ReactNode
  enabled?: boolean
}) {
  const { getNode } = useReactFlow<CommonNodeType>()
  const resolveNodeTitle = (nodeId: string) => getNode(nodeId)?.data.title

  return (
    <AgentInputTruncationContext value={enabled ? resolveNodeTitle : undefined}>
      {children}
    </AgentInputTruncationContext>
  )
}
