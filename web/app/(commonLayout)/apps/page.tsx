import { Apps } from '@/app/components/apps'
import { getRouteMetadata } from '@/app/route-metadata'

export const unstable_dynamicStaleTime = 300

export function generateMetadata() {
  return getRouteMetadata('navigation', ($) => $['menus.apps'])
}

export default function AppsPage() {
  return <Apps />
}
