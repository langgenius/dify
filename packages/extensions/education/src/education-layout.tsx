import { ConsoleRuntimeProviders, RouteOutlet } from '@dify/web-sdk/shell'
import EducationShell from './education-shell'

export function Component() {
  return (
    <ConsoleRuntimeProviders>
      <EducationShell>
        <RouteOutlet />
      </EducationShell>
    </ConsoleRuntimeProviders>
  )
}
