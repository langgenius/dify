import type { ReactNode } from 'react'
import { Fragment } from 'react'
import { Zendesk } from '@/app/components/base/zendesk'
import MainNavLayout from '@/app/components/main-nav/main-nav-layout'
import { ConsoleGlobalMounts } from './global-mounts'
import { ConsoleContextProviders, ConsoleRuntimeProviders } from './providers'

export default function Layout({
  children,
  detailSidebar,
}: {
  children: ReactNode
  detailSidebar?: ReactNode
}) {
  return (
    <Fragment>
      <ConsoleRuntimeProviders>
        <div className="flex h-dvh flex-col overflow-clip">
          <ConsoleContextProviders>
            <MainNavLayout detailSidebar={detailSidebar}>{children}</MainNavLayout>
            <ConsoleGlobalMounts />
          </ConsoleContextProviders>
        </div>
      </ConsoleRuntimeProviders>
      <Zendesk />
    </Fragment>
  )
}
