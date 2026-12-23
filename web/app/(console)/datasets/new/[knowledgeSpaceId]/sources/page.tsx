import { SourcesPage } from '@/features/new-rag/sources/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <SourcesPage knowledgeSpaceId={knowledgeSpaceId} />
}
