import { useParams } from 'react-router'
import { KnowledgeOverviewPage } from '@/features/new-rag/overview/page'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeOverviewPage knowledgeSpaceId={knowledgeSpaceId} />
}
