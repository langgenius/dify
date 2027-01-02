import type { ComponentProps } from 'react'
import { useState } from 'react'
import { RolesAndPermissionsPage } from '../index'

export function PageHarness({
  initialTab,
}: {
  initialTab: ComponentProps<typeof RolesAndPermissionsPage>['tab']
}) {
  const [tab, setTab] = useState(initialTab)
  return (
    <div style={{ height: 700, display: 'flex', flexDirection: 'column' }}>
      <RolesAndPermissionsPage tab={tab} onTabChange={setTab} />
    </div>
  )
}
