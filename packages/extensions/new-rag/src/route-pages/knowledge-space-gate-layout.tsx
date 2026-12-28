import { consoleQuery } from '@dify/web-sdk/console'
import { useSuspenseQuery } from '@tanstack/react-query'
import { Navigate, Outlet } from 'react-router'

export function Component() {
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())

  if (!features.enable_knowledge_fs) return <Navigate to="/datasets" replace />

  return <Outlet />
}
