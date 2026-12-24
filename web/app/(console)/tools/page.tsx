import { Navigate, useSearchParams } from 'react-router'
import { getIntegrationRedirectPathByLegacyToolsSearchParams } from '@/app/components/integrations/routes'
import { searchParamsToRecord } from '@/utils/url-path'

export default function ToolsPage() {
  const [currentSearchParams] = useSearchParams()
  const searchParams = searchParamsToRecord(currentSearchParams)

  return <Navigate to={getIntegrationRedirectPathByLegacyToolsSearchParams(searchParams)} replace />
}
