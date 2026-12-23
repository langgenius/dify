'use client'
import type { ReactNode } from 'react'
import type { PluginDetail } from '../../types'
import { useCallback, useRef } from 'react'
import PluginItem from '../../plugin-item'

type PluginListItemProps = {
  canDeletePlugin: boolean
  canUpdatePlugin: boolean
  onDeletePlugin?: (plugin: PluginDetail, item: HTMLDivElement | null) => void
  plugin: PluginDetail
  stepByStepTourTarget?: string
}

const PluginListItem = ({
  canDeletePlugin,
  canUpdatePlugin,
  onDeletePlugin,
  plugin,
  stepByStepTourTarget,
}: PluginListItemProps) => {
  const itemRef = useRef<HTMLDivElement>(null)
  const handleDelete = useCallback(() => {
    onDeletePlugin?.(plugin, itemRef.current)
  }, [onDeletePlugin, plugin])

  return (
    <div ref={itemRef} data-step-by-step-tour-target={stepByStepTourTarget}>
      <PluginItem
        plugin={plugin}
        canDeletePlugin={canDeletePlugin}
        canUpdatePlugin={canUpdatePlugin}
        onDelete={handleDelete}
      />
    </div>
  )
}

export function PluginListGrid({ children }: { children: ReactNode }) {
  return (
    <div className="pb-3">
      <div className="grid w-full grid-cols-1 gap-3 lg:grid-cols-2">{children}</div>
    </div>
  )
}

type IPluginListProps = {
  canDeletePlugin?: boolean
  canUpdatePlugin?: boolean
  children?: ReactNode
  firstPluginTarget?: string
  onDeletePlugin?: (plugin: PluginDetail, item: HTMLDivElement | null) => void
  pluginList: PluginDetail[]
}

const PluginList = ({
  canDeletePlugin = true,
  canUpdatePlugin = true,
  children,
  firstPluginTarget,
  onDeletePlugin,
  pluginList,
}: IPluginListProps) => {
  return (
    <PluginListGrid>
      {pluginList.map((plugin, index) => (
        <PluginListItem
          key={plugin.plugin_id}
          plugin={plugin}
          canDeletePlugin={canDeletePlugin}
          canUpdatePlugin={canUpdatePlugin}
          onDeletePlugin={onDeletePlugin}
          stepByStepTourTarget={index === 0 ? firstPluginTarget : undefined}
        />
      ))}
      {children}
    </PluginListGrid>
  )
}
export default PluginList
