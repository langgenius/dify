'use client'
import type { PluginDetail } from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import PluginIcon from './plugin-icon'

const MAX_DISPLAY_COUNT = 14
type Props = {
  className?: string
  pluginsById: ReadonlyMap<string, PluginDetail>
  plugins: string[]
}

const PluginsSelected = ({ className, plugins, pluginsById }: Props) => {
  const displayPlugins = plugins.slice(0, MAX_DISPLAY_COUNT)
  const hiddenPluginsCount = plugins.length - displayPlugins.length
  return (
    <div className={cn('flex min-w-0 items-center overflow-hidden', className)}>
      {displayPlugins.map((plugin) => (
        <PluginIcon key={plugin} id={plugin} plugin={pluginsById.get(plugin)} label={plugin} />
      ))}
      {hiddenPluginsCount > 0 && (
        <div className="shrink-0 system-xs-medium text-text-tertiary">+{hiddenPluginsCount}</div>
      )}
    </div>
  )
}
export default memo(PluginsSelected)
