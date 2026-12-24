import { KnowledgeOverviewPage } from '@/features/new-rag/overview/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeOverviewPage knowledgeSpaceId={knowledgeSpaceId} />
}
