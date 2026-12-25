import { MARKETPLACE_CONTAINER_ID } from '@/app/components/plugins/marketplace/constants'
import { EmbeddedMarketplace } from '@/app/components/plugins/marketplace/embedded'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'

const MarketplacePage = () => {
  const { canInstall } = usePluginAccess()

  return (
    <div
      id={MARKETPLACE_CONTAINER_ID}
      className="flex h-full min-h-0 flex-col overflow-y-auto bg-background-default"
    >
      <EmbeddedMarketplace showInstallButton={canInstall} variant="home" />
    </div>
  )
}

export default MarketplacePage
