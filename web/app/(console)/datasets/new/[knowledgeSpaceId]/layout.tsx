import { useParams } from 'react-router'
import { KnowledgeSpaceShell } from '@/features/new-rag/space/shell'

export default function Layout({ children }: { children: React.ReactNode }) {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()
  return <KnowledgeSpaceShell knowledgeSpaceId={knowledgeSpaceId}>{children}</KnowledgeSpaceShell>
}
