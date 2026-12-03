import { HydrationBoundary } from '@tanstack/react-query'
import { prefetchDatasetDetail } from '@/app/(commonLayout)/detail-prefetch'
import Main from './layout-main'

const DatasetDetailLayout = async (props: {
  children: React.ReactNode
  params: Promise<{ datasetId: string }>
}) => {
  const { children, params } = props
  const { datasetId } = await params
  const dehydratedState = await prefetchDatasetDetail(datasetId)

  return (
    <HydrationBoundary state={dehydratedState}>
      <Main datasetId={datasetId}>{children}</Main>
    </HydrationBoundary>
  )
}
export default DatasetDetailLayout
