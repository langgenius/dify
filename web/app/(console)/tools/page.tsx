import { Navigate } from 'react-router'
import { getIntegrationRedirectPathByLegacyToolsSearchParams } from '@/app/components/integrations/routes'
import { useSearchParams } from '@/next/navigation'
import { searchParamsToRecord } from '@/utils/url-path'

export default function ToolsPage() {
  const searchParams = searchParamsToRecord(useSearchParams())

  return <Navigate to={getIntegrationRedirectPathByLegacyToolsSearchParams(searchParams)} replace />
}
