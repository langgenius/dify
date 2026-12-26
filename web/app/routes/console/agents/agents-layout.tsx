import { Outlet } from 'react-router'
import PluginDependency from '@/app/components/workflow/plugin-dependency'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { ConsoleNotFound } from '../not-found'

export function Component() {
  if (!isAgentV2Enabled()) return <ConsoleNotFound />

  return (
    <>
      <PluginDependency />
      <Outlet />
    </>
  )
}
