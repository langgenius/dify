import type { PropsWithChildren } from 'react'
import WebAppStoreProvider from '@/context/web-app-provider'
import AuthSessionBoundary from './components/auth-session-boundary'
import Splash from './components/splash'

const Layout = ({ children }: PropsWithChildren) => {
  return (
    <div className="h-dvh min-w-75">
      <AuthSessionBoundary>
        <WebAppStoreProvider>
          <Splash>{children}</Splash>
        </WebAppStoreProvider>
      </AuthSessionBoundary>
    </div>
  )
}

export default Layout
