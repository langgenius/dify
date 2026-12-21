import { IS_DEV } from '@/config'
import { env } from '@/env'
import dynamic from '@/next/dynamic'

const Agentation = IS_DEV
  ? dynamic(() => import('agentation').then((module) => module.Agentation), { ssr: false })
  : null

export function AgentationLoader() {
  if (!Agentation || !env.NEXT_PUBLIC_ENABLE_AGENTATION) return null

  return <Agentation />
}
