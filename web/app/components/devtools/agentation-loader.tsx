import { lazy, Suspense } from 'react'
import { IS_DEV } from '@/config'
import { env } from '@/env'

const Agentation = IS_DEV
  ? lazy(() => import('agentation').then((module) => ({ default: module.Agentation })))
  : null

export function AgentationLoader() {
  if (!Agentation || !env.NEXT_PUBLIC_ENABLE_AGENTATION) return null

  return (
    <Suspense fallback={null}>
      <Agentation />
    </Suspense>
  )
}
