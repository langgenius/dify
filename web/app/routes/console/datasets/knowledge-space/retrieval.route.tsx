import { useParams } from 'react-router'
import { RetrievalTestPage } from '@/features/new-rag/retrieval/page'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <RetrievalTestPage knowledgeSpaceId={knowledgeSpaceId} />
}
