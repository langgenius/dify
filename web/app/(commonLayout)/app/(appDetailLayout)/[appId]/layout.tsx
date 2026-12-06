import { HydrationBoundary } from '@tanstack/react-query'
import { prefetchAppDetail } from '@/app/(commonLayout)/detail-prefetch'
import Main from './layout-main'

const AppDetailLayout = async (props: {
  children: React.ReactNode
  params: Promise<{ appId: string }>
}) => {
  const { children, params } = props
  const { appId } = await params
  const dehydratedState = await prefetchAppDetail(appId)

  return (
    <HydrationBoundary state={dehydratedState}>
      <Main appId={appId}>{children}</Main>
    </HydrationBoundary>
  )
}
export default AppDetailLayout
