import type { BlockIconProps } from './block-icon-view'
import { memo } from 'react'
import { API_PREFIX } from '@/config'
import BlockIconView from './block-icon-view'

const normalizeToolIconUrl = (toolIcon: string) => {
  const protectedPluginIconPath = '/workspaces/current/plugin/icon'
  const pathIndex = toolIcon.indexOf(protectedPluginIconPath)

  if (pathIndex < 0) return toolIcon

  return `${API_PREFIX}${toolIcon.slice(pathIndex)}`
}

const BlockIcon = (props: BlockIconProps) => {
  return <BlockIconView {...props} normalizeToolIconUrl={normalizeToolIconUrl} />
}

export default memo(BlockIcon)
