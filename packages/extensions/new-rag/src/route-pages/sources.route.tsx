import { SourcesPage } from '@dify-ext/new-rag/sources/page'
import { useParams } from 'react-router'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <SourcesPage knowledgeSpaceId={knowledgeSpaceId} />
}
