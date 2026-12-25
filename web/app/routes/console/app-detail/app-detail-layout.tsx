import { useParams } from 'react-router'
import { RouteOutlet } from '../../helpers'
import Main from './app-detail-shell'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()
  return (
    <Main key={appId} appId={appId}>
      <RouteOutlet />
    </Main>
  )
}
