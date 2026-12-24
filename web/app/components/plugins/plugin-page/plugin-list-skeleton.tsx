import { PluginItemSkeleton } from '../plugin-item'
import { PluginListGrid } from './list'

const PluginListSkeleton = () => {
  return (
    <PluginListGrid>
      {Array.from({ length: 6 }, (_, index) => (
        <PluginItemSkeleton key={index} />
      ))}
    </PluginListGrid>
  )
}

export default PluginListSkeleton
