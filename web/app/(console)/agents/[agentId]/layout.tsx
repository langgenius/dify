import type { ReactNode } from 'react'
import { AgentDetailLayout } from '@/features/agent-v2/agent-detail/layout'
import { useParams } from '@/next/navigation'

export default function Layout({ children }: { children: ReactNode }) {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <AgentDetailLayout agentId={agentId}>{children}</AgentDetailLayout>
}
