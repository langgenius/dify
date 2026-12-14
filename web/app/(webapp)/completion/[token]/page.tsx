import { memo } from 'react'
import Main from '@/app/components/share/text-generation'
import AuthenticatedLayout from '../../_components/authenticated-layout'

const Completion = () => {
  return (
    <AuthenticatedLayout>
      <Main />
    </AuthenticatedLayout>
  )
}

export default memo(Completion)
