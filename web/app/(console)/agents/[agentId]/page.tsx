import { Navigate, useParams } from 'react-router'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <Navigate to={`/agents/${agentId}/configure`} replace />
}
