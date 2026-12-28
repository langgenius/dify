import type { ReactNode } from 'react'
import type { PluginDetail } from '../../types'
import { useRef } from 'react'
import PluginItem from '../../plugin-item'

type PluginListItemProps = {
  isSelected: boolean
  onDeletePlugin: (plugin: PluginDetail, item: HTMLDivElement | null) => void
  onSelectPlugin: (id: string) => void
  plugin: PluginDetail
  stepByStepTourTarget?: string
}

const PluginListItem = ({
  isSelected,
  onDeletePlugin,
  onSelectPlugin,
  plugin,
  stepByStepTourTarget,
}: PluginListItemProps) => {
  const itemRef = useRef<HTMLDivElement>(null)

  return (
    <div ref={itemRef} data-step-by-step-tour-target={stepByStepTourTarget}>
      <PluginItem
        plugin={plugin}
        isSelected={isSelected}
        onDelete={() => onDeletePlugin(plugin, itemRef.current)}
        onSelect={() => onSelectPlugin(plugin.plugin_id)}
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

type PluginListProps = Pick<PluginListItemProps, 'onDeletePlugin' | 'onSelectPlugin'> & {
  children?: ReactNode
  firstPluginTarget?: string
  pluginList: PluginDetail[]
  selectedPluginId?: string
}

const PluginList = ({
  children,
  firstPluginTarget,
  onDeletePlugin,
  onSelectPlugin,
  pluginList,
  selectedPluginId,
}: PluginListProps) => {
  return (
    <PluginListGrid>
      {pluginList.map((plugin, index) => (
        <PluginListItem
          key={plugin.plugin_id}
          plugin={plugin}
          isSelected={plugin.plugin_id === selectedPluginId}
          onDeletePlugin={onDeletePlugin}
          onSelectPlugin={onSelectPlugin}
          stepByStepTourTarget={index === 0 ? firstPluginTarget : undefined}
        />
      ))}
      {children}
    </PluginListGrid>
  )
}
export default PluginList
