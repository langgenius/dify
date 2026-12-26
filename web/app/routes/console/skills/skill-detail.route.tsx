import SkillDetailPage from '@/features/skills/detail/route'
import { ParamBoundary } from '../../helpers'

export function Component() {
  return (
    <ParamBoundary>
      <SkillDetailPage />
    </ParamBoundary>
  )
}
