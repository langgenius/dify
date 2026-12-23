import SnippetEvaluationPage from '@/app/components/snippets/snippet-evaluation-page'
import { useParams } from '@/next/navigation'

const Page = () => {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <SnippetEvaluationPage snippetId={snippetId} />
}

export default Page
