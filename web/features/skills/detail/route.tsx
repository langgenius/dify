import { useParams } from 'react-router'
import { SkillDetailPage } from './page'

export default function SkillDetailPageRoute() {
  const { skillId = '' } = useParams<{ skillId: string }>()

  return <SkillDetailPage key={skillId} skillId={skillId} />
}
