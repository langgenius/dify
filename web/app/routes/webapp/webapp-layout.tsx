import WebAppStoreProvider from '@/context/web-app-provider'
import { RouteOutlet } from '../helpers'
import AuthSessionBoundary from './components/auth-session-boundary'
import Splash from './components/splash'

export function Component() {
  return (
    <div className="h-dvh min-w-75">
      <AuthSessionBoundary>
        <WebAppStoreProvider>
          <Splash>
            <RouteOutlet />
          </Splash>
        </WebAppStoreProvider>
      </AuthSessionBoundary>
    </div>
  )
}
