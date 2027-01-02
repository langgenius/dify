import { useParams } from 'react-router'
import { RouteOutlet } from '@/app/routes/helpers'
import { KnowledgeSpaceShell } from '@/features/new-rag/space/shell'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()
  return (
    <KnowledgeSpaceShell key={knowledgeSpaceId} knowledgeSpaceId={knowledgeSpaceId}>
      <RouteOutlet />
    </KnowledgeSpaceShell>
  )
}
