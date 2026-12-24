import { Navigate } from 'react-router'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <Navigate to={`/agents/${agentId}/configure`} replace />
}
