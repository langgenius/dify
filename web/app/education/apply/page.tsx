import { Navigate, useSearchParams } from 'react-router'
import EducationApplyRoute from './application-entry'

export default function Page() {
  const [searchParams] = useSearchParams()
  const token = searchParams.get('token')

  if (!token) return <Navigate to="/education/verify" replace />

  return <EducationApplyRoute token={token} />
}
