import { Navigate } from 'react-router'
import { useSearchParams } from '@/next/navigation'
import EducationApplyRoute from './application-entry'

export default function Page() {
  const token = useSearchParams().get('token')

  if (!token) return <Navigate to="/education/verify" replace />

  return <EducationApplyRoute token={token} />
}
