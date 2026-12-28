import { RetrievalTestPage } from '@dify-ext/new-rag/retrieval/page'
import { useParams } from 'react-router'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <RetrievalTestPage knowledgeSpaceId={knowledgeSpaceId} />
}
