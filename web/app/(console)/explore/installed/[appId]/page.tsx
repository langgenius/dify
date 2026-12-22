import { Navigate } from 'react-router'
import { buildInstalledAppPath } from '@/app/components/explore/installed-app/routes'
import { useParams } from '@/next/navigation'

function InstalledApp() {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Navigate to={buildInstalledAppPath(appId)} replace />
}

export default InstalledApp
