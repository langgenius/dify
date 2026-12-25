import type { ReactNode } from 'react'
import PluginDependency from '@/app/components/workflow/plugin-dependency'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import ConsoleNotFound from '../not-found'

export default function Layout({ children }: { children: ReactNode }) {
  if (!isAgentV2Enabled()) return <ConsoleNotFound />

  return (
    <>
      <PluginDependency />
      {children}
    </>
  )
}
