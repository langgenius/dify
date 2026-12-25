import { useParams } from 'react-router'
import { SourcesPage } from '@/features/new-rag/sources/page'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <SourcesPage knowledgeSpaceId={knowledgeSpaceId} />
}
