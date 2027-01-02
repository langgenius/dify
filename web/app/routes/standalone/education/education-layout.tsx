import { ConsoleRuntimeProviders } from '@/app/routes/console/providers'
import { RouteOutlet } from '../../helpers'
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
