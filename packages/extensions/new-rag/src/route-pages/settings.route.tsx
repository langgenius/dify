import { KnowledgeSettingsPage } from '@dify-ext/new-rag/settings/page'
import { useParams } from 'react-router'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <KnowledgeSettingsPage knowledgeSpaceId={knowledgeSpaceId} />
}
