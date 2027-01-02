import { useParams } from 'react-router'
import Configuration from '@/app/components/app/configuration'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Configuration key={appId} />
}
