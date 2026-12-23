import { Suspense } from 'react'
import AccessPoint from '@/app/components/app/access-point'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useParams } from '@/next/navigation'

export default function AppAccessPointPage() {
  const { appId = '' } = useParams<{ appId: string }>()

  return (
    <Suspense fallback={<LoadingPlaceholder className="h-full" />}>
      <AccessPoint appId={appId} />
    </Suspense>
  )
}
