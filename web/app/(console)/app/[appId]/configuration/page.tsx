import { useParams } from 'react-router'
import Configuration from '@/app/components/app/configuration'

const IConfiguration = () => {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Configuration key={appId} />
}

export default IConfiguration
