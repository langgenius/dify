import { useParams } from 'react-router'
import SnippetPage from '@/app/components/snippets'

export function Component() {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <SnippetPage key={snippetId} snippetId={snippetId} />
}
