import { Suspense } from 'react'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useParams } from '@/next/navigation'
import OverviewView from './view'

const Overview = () => {
  const { appId = '' } = useParams<{ appId: string }>()

  return (
    <Suspense fallback={<LoadingPlaceholder className="h-full" />}>
      <OverviewView appId={appId} />
    </Suspense>
  )
}

export default Overview
