import { KnowledgeOverviewPage } from '@dify-ext/new-rag/overview/page'
import { useParams } from 'react-router'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeOverviewPage knowledgeSpaceId={knowledgeSpaceId} />
}
