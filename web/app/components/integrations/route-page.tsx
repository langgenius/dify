import { useLocation } from 'react-router'
import IntegrationsPage from '@/app/components/integrations'
import { getIntegrationRouteTargetBySlug } from './routes'

export function IntegrationsRoutePage() {
  const { pathname } = useLocation()
  const target = getIntegrationRouteTargetBySlug(pathname.split('/').filter(Boolean).slice(1))

  if (target.type !== 'section') return null

  return <IntegrationsPage section={target.section} syncDocumentTitle />
}
