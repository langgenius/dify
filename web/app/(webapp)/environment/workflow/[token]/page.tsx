import { memo } from 'react'
import Main from '@/app/components/share/text-generation'
import AuthenticatedLayout from '../../../_components/authenticated-layout'

const EnvironmentWorkflow = () => {
  return (
    <AuthenticatedLayout>
      <Main isWorkflow />
    </AuthenticatedLayout>
  )
}

export default memo(EnvironmentWorkflow)
