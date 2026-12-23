import AppAccessConfigPage from '@/app/components/app/access-config'
import { useParams } from '@/next/navigation'

const AccessConfig = () => {
  const { appId = '' } = useParams<{ appId: string }>()

  return <AppAccessConfigPage appId={appId} />
}

export default AccessConfig
