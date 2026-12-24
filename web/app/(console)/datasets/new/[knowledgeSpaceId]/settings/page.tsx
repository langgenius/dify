import { useParams } from 'react-router'
import { KnowledgeSettingsPage } from '@/features/new-rag/settings/page'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeSettingsPage knowledgeSpaceId={knowledgeSpaceId} />
}
