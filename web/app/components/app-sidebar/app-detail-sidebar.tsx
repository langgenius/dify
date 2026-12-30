import { useMatch } from 'react-router'
import { debugModelConfigsStorage } from '@/app/components/app/configuration/debug/storage'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { useStorageValue } from '@/utils/storage'
import AppDetailSection from './app-detail-section'
import { AppDetailTop } from './app-detail-top'

export function AppDetailSidebar() {
  const debugModelConfigs = useStorageValue(debugModelConfigsStorage)
  const configuredAppId = useMatch('/app/:appId/configuration')?.params.appId
  // Multi-model debugging shows one column per model.
  const pageNeedsRoom = !!configuredAppId && !!debugModelConfigs[configuredAppId]?.multiple

  return (
    <DetailSidebarFrame
      pageNeedsRoom={pageNeedsRoom}
      renderTop={({ expand, onToggle }) => <AppDetailTop expand={expand} onToggle={onToggle} />}
      renderSection={({ expand }) => <AppDetailSection expand={expand} />}
    />
  )
}
