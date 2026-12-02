import { HydrationBoundary } from '@tanstack/react-query'
import { prefetchAppDetail } from '@/app/(commonLayout)/detail-prefetch'

export default async function AppDetailSidebarLayout(props: {
  children: React.ReactNode
  params: Promise<{ appId: string }>
}) {
  const { children, params } = props
  const { appId } = await params
  const dehydratedState = await prefetchAppDetail(appId)

  return <HydrationBoundary state={dehydratedState}>{children}</HydrationBoundary>
}
