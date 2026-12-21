import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { redirect } from '@/next/navigation'
import { consoleQuery } from '@/service/console'

export default function Layout({ children }: { children: ReactNode }) {
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())

  if (!features.enable_knowledge_fs) redirect('/datasets')

  return children
}
