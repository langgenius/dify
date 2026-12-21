import { AppDetailSidebar } from '@/app/components/app-sidebar/app-detail-sidebar'
import { DatasetDetailSidebar } from '@/app/components/app-sidebar/dataset-detail-sidebar'
import { SnippetDetailSidebar } from '@/app/components/snippets/components/snippet-detail-sidebar'
import { AgentDetailSidebar } from '@/features/agent-v2/agent-detail/detail-sidebar'
import { ExternalAgentDetailSidebar } from '@/features/agent-v2/external-agent/detail-sidebar'
import { useParams } from '@/next/navigation'

export function AppDetailSidebarSlot() {
  return <AppDetailSidebar />
}

export function DatasetDetailSidebarSlot() {
  return <DatasetDetailSidebar />
}

export function SnippetDetailSidebarSlot() {
  return <SnippetDetailSidebar />
}

export function AgentDetailSidebarSlot() {
  return <AgentDetailSidebar />
}

export function ExternalAgentDetailSidebarSlot() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <ExternalAgentDetailSidebar agentId={agentId} />
}
