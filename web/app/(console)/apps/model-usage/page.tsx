import ModelUsagePage from '@/app/components/model-usage'
import { getRouteMetadata } from '@/app/route-metadata'

export function generateMetadata() {
  return getRouteMetadata('modelUsage', ($) => $['metadata.title'])
}

export default function Page() {
  return <ModelUsagePage />
}
