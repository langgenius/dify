import { useSuspenseQuery } from '@tanstack/react-query'
import { Navigate, Outlet } from 'react-router'
import { consoleQuery } from '@/service/console'

export function Component() {
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())

  if (!features.enable_knowledge_fs) return <Navigate to="/datasets" replace />

  return <Outlet />
}
