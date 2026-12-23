import { KnowledgeSettingsPage } from '@/features/new-rag/settings/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeSettingsPage knowledgeSpaceId={knowledgeSpaceId} />
}
