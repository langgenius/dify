import { KnowledgeSpaceShell } from '@dify-ext/new-rag/space/shell'
import { RouteOutlet } from '@dify/web-sdk/shell'
import { useParams } from 'react-router'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()
  return (
    <KnowledgeSpaceShell key={knowledgeSpaceId} knowledgeSpaceId={knowledgeSpaceId}>
      <RouteOutlet />
    </KnowledgeSpaceShell>
  )
}
