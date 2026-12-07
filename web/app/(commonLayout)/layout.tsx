import type { ReactNode } from 'react'
import { Fragment } from 'react'
import { Zendesk } from '@/app/components/base/zendesk'
import MainNavLayout from '@/app/components/main-nav/server'
import { CommonLayoutGlobalMounts } from './global-mounts'
import { ConsoleContextProviders, ConsoleRuntimeProviders } from './providers'

export default async function Layout({
  children,
  detailSidebar,
}: {
  children: ReactNode
  detailSidebar: ReactNode
}) {
  return (
    <Fragment>
      <ConsoleRuntimeProviders>
        <div className="flex h-dvh flex-col overflow-hidden">
          <ConsoleContextProviders>
            <MainNavLayout detailSidebar={detailSidebar}>{children}</MainNavLayout>
            <CommonLayoutGlobalMounts />
          </ConsoleContextProviders>
        </div>
      </ConsoleRuntimeProviders>
      <Zendesk />
    </Fragment>
  )
}
