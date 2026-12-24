import { Navigate, useSearchParams } from 'react-router'

export default function ForgotPassword() {
  const [searchParams] = useSearchParams()
  const query = searchParams.toString()

  return <Navigate to={query ? `/reset-password?${query}` : '/reset-password'} replace />
}
