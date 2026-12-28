import { useParams } from 'react-router'
import SnippetEvaluationPage from '@/app/components/snippets/snippet-evaluation-page'

export function Component() {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <SnippetEvaluationPage key={snippetId} snippetId={snippetId} />
}
