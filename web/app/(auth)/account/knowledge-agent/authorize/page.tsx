import { Navigate } from 'react-router'
import { useSearchParams } from '@/next/navigation'

// Agents that registered before the consent page served every MCP server still open this URL.
export default function KnowledgeAgentAuthorize() {
  const searchParams = useSearchParams()

  return <Navigate to={`/account/mcp/authorize?${searchParams.toString()}`} replace />
}
