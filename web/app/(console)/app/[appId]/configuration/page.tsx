import Configuration from '@/app/components/app/configuration'
import { useParams } from '@/next/navigation'

const IConfiguration = () => {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Configuration key={appId} />
}

export default IConfiguration
