import { memo } from 'react'
import { useParams } from 'react-router'
import HumanInputV2Form from '@/features/human-input/public/form'

const FormContent = () => {
  const { token = '' } = useParams<{ token: string }>()

  return <HumanInputV2Form key={token} token={token} />
}

export default memo(FormContent)
