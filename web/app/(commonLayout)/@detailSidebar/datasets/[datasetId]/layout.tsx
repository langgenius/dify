import { HydrationBoundary } from '@tanstack/react-query'
import { prefetchDatasetDetail } from '@/app/(commonLayout)/detail-prefetch'

export default async function DatasetDetailSidebarLayout(props: {
  children: React.ReactNode
  params: Promise<{ datasetId: string }>
}) {
  const { children, params } = props
  const { datasetId } = await params
  const dehydratedState = await prefetchDatasetDetail(datasetId)

  return <HydrationBoundary state={dehydratedState}>{children}</HydrationBoundary>
}
