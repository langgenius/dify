import { Navigate, useLocation } from 'react-router'

export function ExploreAppsRedirect() {
  const location = useLocation()
  return <Navigate to={{ pathname: '/', search: location.search, hash: location.hash }} replace />
}
