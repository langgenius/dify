import { Navigate, useParams } from 'react-router'

const Page = () => {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <Navigate to={`/snippets/${snippetId}/orchestrate`} replace />
}

export default Page
