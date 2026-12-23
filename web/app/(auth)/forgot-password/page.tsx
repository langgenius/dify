import { Navigate } from 'react-router'
import { useSearchParams } from '@/next/navigation'

export default function ForgotPassword() {
  const query = useSearchParams().toString()

  return <Navigate to={query ? `/reset-password?${query}` : '/reset-password'} replace />
}
