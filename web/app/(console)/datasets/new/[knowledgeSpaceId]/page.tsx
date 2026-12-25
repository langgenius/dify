import { useParams } from 'react-router'
import { KnowledgeOverviewPage } from '@/features/new-rag/overview/page'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeOverviewPage knowledgeSpaceId={knowledgeSpaceId} />
}
