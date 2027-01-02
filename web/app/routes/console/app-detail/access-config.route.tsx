import { useParams } from 'react-router'
import AppAccessConfigPage from '@/app/components/app/access-config'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()

  return <AppAccessConfigPage appId={appId} />
}
