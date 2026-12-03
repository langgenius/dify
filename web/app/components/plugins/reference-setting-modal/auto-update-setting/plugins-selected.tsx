'use client'
import type { FC } from 'react'
import type { PluginDetail } from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import PluginIcon from './plugin-icon'

const MAX_DISPLAY_COUNT = 14
type Props = Readonly<{
  className?: string
  pluginsById: ReadonlyMap<string, PluginDetail>
  plugins: string[]
}>

const PluginsSelected: FC<Props> = ({ className, plugins, pluginsById }) => {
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
export default React.memo(PluginsSelected)
