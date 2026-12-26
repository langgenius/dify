import type { ReactNode } from 'react'
import { useParams } from 'react-router'
import { AgentDetailLayout } from '@/features/agent-v2/agent-detail/layout'

export default function Layout({ children }: { children: ReactNode }) {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <AgentDetailLayout agentId={agentId}>{children}</AgentDetailLayout>
}
