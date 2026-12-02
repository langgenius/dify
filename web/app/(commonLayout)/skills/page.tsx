import { getRouteMetadata } from '@/app/route-metadata'
import SkillsPage from '@/features/skills/list/page'

export const unstable_dynamicStaleTime = 300

export function generateMetadata() {
  return getRouteMetadata('skill', ($) => $['skillManagement.title'])
}

export default function Page() {
  return <SkillsPage />
}
