import type { ToolNodeType } from '../nodes/tool/types'
import type { Node, ToolWithProvider } from '../types'
import { BlockEnum } from '../types'

type IconValue = ToolWithProvider['icon']

export type ToolIconSources = {
  toolIcon?: IconValue
  toolIconDark?: IconValue
  toolProviderType?: ToolWithProvider['type']
}

const isToolNode = (data: Node['data']): data is ToolNodeType => data.type === BlockEnum.Tool

export const getInlineToolIconSources = (data?: Node['data']): ToolIconSources => {
  if (data && isToolNode(data)) {
    return {
      toolProviderType: data.provider_type,
      toolIcon: data.provider_icon,
      toolIconDark: data.provider_icon_dark,
    }
  }

  return { toolIcon: undefined }
}
