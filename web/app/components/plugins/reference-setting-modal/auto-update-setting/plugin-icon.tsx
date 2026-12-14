import type { PluginDetail } from '@/app/components/plugins/types'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { PluginSource } from '@/app/components/plugins/types'
import { getWorkspacePluginIconUrl } from '@/app/components/plugins/utils'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'

export default function PluginIcon({
  id,
  plugin,
  label,
}: {
  id: string
  plugin?: PluginDetail
  label?: string
}) {
  const primaryIcon =
    plugin && plugin.source !== PluginSource.marketplace
      ? getWorkspacePluginIconUrl(plugin.declaration.icon, plugin.tenant_id)
      : getMarketplacePluginIconUrl(id)
  return (
    <PluginIdentityIcon
      size={24}
      label={label}
      category={plugin?.declaration.category}
      src={primaryIcon}
      darkSrc={plugin && getWorkspacePluginIconUrl(plugin.declaration.icon_dark, plugin.tenant_id)}
    />
  )
}
