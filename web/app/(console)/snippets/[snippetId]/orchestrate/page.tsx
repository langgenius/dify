import SnippetPage from '@/app/components/snippets'
import { useParams } from '@/next/navigation'

const Page = () => {
  const { snippetId = '' } = useParams<{ snippetId: string }>()

  return <SnippetPage snippetId={snippetId} />
}

export default Page
