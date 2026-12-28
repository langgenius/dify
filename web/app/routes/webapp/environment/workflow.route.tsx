import Main from '@/app/components/share/text-generation'
import { ParamBoundary } from '../../helpers'
import AuthenticatedLayout from '../components/authenticated-layout'

export function Component() {
  return (
    <ParamBoundary>
      <AuthenticatedLayout>
        <Main isWorkflow />
      </AuthenticatedLayout>
    </ParamBoundary>
  )
}
