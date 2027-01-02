import HeaderWrapper from '@/app/components/header/header-wrapper'
import { ConsoleContextProviders, ConsoleRuntimeProviders } from '@/app/routes/console/providers'
import { RouteOutlet } from '../../helpers'
import Header from './header'

export function Component() {
  return (
    <ConsoleRuntimeProviders>
      <div className="flex h-dvh flex-col overflow-hidden bg-background-body">
        <ConsoleContextProviders>
          <HeaderWrapper>
            <Header />
          </HeaderWrapper>
          <div className="relative flex h-0 min-h-0 shrink-0 grow flex-col overflow-y-auto bg-components-panel-bg">
            <RouteOutlet />
          </div>
        </ConsoleContextProviders>
      </div>
    </ConsoleRuntimeProviders>
  )
}
