import Main from '@/app/components/explore/installed-app'
import { useParams } from '@/next/navigation'

function InstalledApp() {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Main id={appId} />
}

export default InstalledApp
