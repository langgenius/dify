import { useParams } from 'react-router'
import SnippetPage from '@/app/components/snippets'

const Page = () => {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <SnippetPage snippetId={snippetId} />
}

export default Page
