import { useSuspenseQuery } from '@tanstack/react-query'
import { Navigate } from 'react-router'
import {
  buildIntegrationPath,
  getIntegrationRouteTargetBySlug,
} from '@/app/components/integrations/routes'
import { useParams, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { searchParamsToRecord } from '@/utils/url-path'
import ConsoleNotFound from '../../not-found'

/** The malware scanners section only exists in workspaces that have the feature turned on. */
function FileScanSectionGuard() {
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())

  return features.enable_file_scan ? null : (
    <Navigate to={buildIntegrationPath('provider')} replace />
  )
}

export default function IntegrationsRoutePage() {
  const { slug } = useParams<{ slug?: string[] }>()
  const searchParams = useSearchParams()
  const target = getIntegrationRouteTargetBySlug(slug, searchParamsToRecord(searchParams))

  if (target.type === 'redirect') return <Navigate to={target.destination} replace />

  if (target.type === 'not-found') return <ConsoleNotFound />

  return target.section === 'file-scan' ? <FileScanSectionGuard /> : null
}
