import { getRouteMetadata } from '@/app/route-metadata'
import { HomePage } from '@/features/home/page'
import { requireServerConsoleWorkspace } from './workspace-access'

export function generateMetadata() {
  return getRouteMetadata('navigation', ($) => $['mainNav.home'])
}

export default async function Page() {
  await requireServerConsoleWorkspace()
  return <HomePage />
}
