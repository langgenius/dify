import { getRouteMetadata } from '@/app/route-metadata'
import ModelUsagePage from '@/app/components/model-usage'

export function generateMetadata() {
  return getRouteMetadata('modelUsage', ($) => $['metadata.title'])
}

export default function Page() {
  return <ModelUsagePage />
}
