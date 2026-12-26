import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { Navigate } from 'react-router'
import { consoleQuery } from '@/service/console'

export default function Layout({ children }: { children: ReactNode }) {
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())

  if (!features.enable_knowledge_fs) return <Navigate to="/datasets" replace />

  return children
}
