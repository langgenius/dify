import type { IAmplitudeProps } from './AmplitudeProvider'
import { lazy, Suspense } from 'react'

const AmplitudeProvider = lazy(() =>
  import('./AmplitudeProvider').then((module) => ({ default: module.AmplitudeProvider })),
)

function LazyAmplitudeProvider(props: IAmplitudeProps) {
  return (
    <Suspense fallback={null}>
      <AmplitudeProvider {...props} />
    </Suspense>
  )
}

export default LazyAmplitudeProvider
