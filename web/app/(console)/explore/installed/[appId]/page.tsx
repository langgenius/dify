import { Navigate, useParams } from 'react-router'
import { buildInstalledAppPath } from '@/app/components/explore/installed-app/routes'

function InstalledApp() {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Navigate to={buildInstalledAppPath(appId)} replace />
}

export default InstalledApp
