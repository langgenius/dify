import type { ReactNode } from 'react'
import { dehydrate, HydrationBoundary, noop } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { getConsoleBootstrap, requireServerConsoleWorkspace } from './workspace-access'

export async function ConsoleHydrationBoundary({
  children,
  accountOnly = false,
}: {
  children: ReactNode
  accountOnly?: boolean
}) {
  const { profile, queryClient } = accountOnly
    ? await getConsoleBootstrap()
    : await requireServerConsoleWorkspace()

  if (profile && !accountOnly) {
    await Promise.all([
      queryClient
        .query(consoleQuery.workspaces.current.summary.get.queryOptions({ retry: false }))
        .catch(noop),
      queryClient
        .query(
          consoleQuery.workspaces.current.rbac.myPermissions.get.queryOptions({ retry: false }),
        )
        .catch(noop),
      queryClient.query(consoleQuery.features.get.queryOptions({ retry: false })).catch(noop),
    ])
  }

  return <HydrationBoundary state={dehydrate(queryClient)}>{children}</HydrationBoundary>
}
