import { useParams } from 'react-router'
import Main from '@/app/components/explore/installed-app'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Main key={appId} id={appId} />
}
