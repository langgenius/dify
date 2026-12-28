import { DocumentsPage } from '@dify-ext/new-rag/documents/page'
import { useParams } from 'react-router'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <DocumentsPage knowledgeSpaceId={knowledgeSpaceId} />
}
