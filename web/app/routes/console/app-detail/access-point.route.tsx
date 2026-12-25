import { Suspense } from 'react'
import { useParams } from 'react-router'
import AccessPoint from '@/app/components/app/access-point'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()

  return (
    <Suspense fallback={<LoadingPlaceholder className="h-full" />}>
      <AccessPoint appId={appId} />
    </Suspense>
  )
}
