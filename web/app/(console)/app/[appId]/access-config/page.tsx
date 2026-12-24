import { useParams } from 'react-router'
import AppAccessConfigPage from '@/app/components/app/access-config'

const AccessConfig = () => {
  const { appId = '' } = useParams<{ appId: string }>()

  return <AppAccessConfigPage appId={appId} />
}

export default AccessConfig
