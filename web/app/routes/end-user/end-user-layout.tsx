import EndUserLayout from '@/app/components/end-user/layout'
import { RouteOutlet } from '../helpers'

export function Component() {
  return (
    <EndUserLayout>
      <RouteOutlet />
    </EndUserLayout>
  )
}
