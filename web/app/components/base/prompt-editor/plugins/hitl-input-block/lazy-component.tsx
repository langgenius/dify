import type { ComponentProps } from 'react'
import { lazy, Suspense } from 'react'

const HITLInputBlockComponent = lazy(() => import('./component'))

function LazyHITLInputBlockComponent(props: ComponentProps<typeof HITLInputBlockComponent>) {
  return (
    <Suspense fallback={null}>
      <HITLInputBlockComponent {...props} />
    </Suspense>
  )
}

export default LazyHITLInputBlockComponent
