'use client'

import type { InstallBundleCompleteCallback } from '@/app/components/plugins/install-plugin/install-bundle'
import { useCallback, useState } from 'react'
import InstallBundle from '@/app/components/plugins/install-plugin/install-bundle'
import { useStore } from './store'

type Props = {
  onInstallComplete?: InstallBundleCompleteCallback
}

const PluginDependency = ({ onInstallComplete }: Props) => {
  const dependencies = useStore((s) => s.dependencies)
  const [retainedDependencies, setRetainedDependencies] = useState(dependencies)
  if (dependencies.length > 0 && dependencies !== retainedDependencies)
    setRetainedDependencies(dependencies)

  const handleCancelInstallBundle = useCallback(() => {
    const { setDependencies } = useStore.getState()
    setDependencies([])
  }, [])

  if (!retainedDependencies.length) return null

  return (
    <InstallBundle
      open={dependencies.length > 0}
      fromDSLPayload={dependencies.length > 0 ? dependencies : retainedDependencies}
      onClose={handleCancelInstallBundle}
      onInstallComplete={onInstallComplete}
    />
  )
}

export default PluginDependency
