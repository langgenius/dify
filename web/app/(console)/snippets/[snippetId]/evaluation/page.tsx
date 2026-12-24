import { useParams } from 'react-router'
import SnippetEvaluationPage from '@/app/components/snippets/snippet-evaluation-page'

const Page = () => {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <SnippetEvaluationPage snippetId={snippetId} />
}

export default Page
