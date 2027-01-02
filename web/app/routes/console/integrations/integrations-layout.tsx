import { Suspense } from 'react'
import { Outlet } from 'react-router'
import { IntegrationsRoutePage } from '@/app/components/integrations/route-page'

// Rendered here so the page stays mounted across sections; the route segment only validates the slug.
export function Component() {
  return (
    <>
      <IntegrationsRoutePage />
      <Suspense fallback={null}>
        <Outlet />
      </Suspense>
    </>
  )
}
