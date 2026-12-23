import { memo } from 'react'
import Main from '@/app/components/share/text-generation'
import AuthenticatedLayout from '../../_components/authenticated-layout'

const Workflow = () => {
  return (
    <AuthenticatedLayout>
      <Main isWorkflow />
    </AuthenticatedLayout>
  )
}

export default memo(Workflow)
