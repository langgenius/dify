import { AuthShell } from '@/app/components/auth-shell'
import { RouteOutlet } from '../../helpers'

export function Component() {
  return (
    <AuthShell header={false} wide>
      <RouteOutlet />
    </AuthShell>
  )
}
