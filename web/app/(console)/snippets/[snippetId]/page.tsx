import { Navigate } from 'react-router'
import { useParams } from '@/next/navigation'

const Page = () => {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <Navigate to={`/snippets/${snippetId}/orchestrate`} replace />
}

export default Page
