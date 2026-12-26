import type { PropsWithChildren } from 'react'
import type { IntegrationSection } from '@/app/components/integrations/routes'
import type { RouteMetadata, RouteMetadataArgs } from '@/app/route-handle'
import { getIntegrationRouteTargetBySlug } from '@/app/components/integrations/routes'
import { getTranslation } from '@/i18n/translation'
import { splitSplat } from '@/utils/url-path'

const getIntegrationSectionTitle = async (section: IntegrationSection) => {
  if (section === 'mcp') return 'MCP'
  if (section === 'workflow-tool') {
    const { t } = await getTranslation('navigation')
    return t(($) => $['common.workflowAsTool'], { ns: 'navigation' })
  }
  if (section === 'trigger' || section === 'agent-strategy' || section === 'extension') {
    const { t } = await getTranslation('plugin')
    if (section === 'trigger') return t(($) => $['categorySingle.trigger'], { ns: 'plugin' })
    if (section === 'agent-strategy') return t(($) => $['categorySingle.agent'], { ns: 'plugin' })
    return t(($) => $['categorySingle.extension'], { ns: 'plugin' })
  }

  if (section === 'file-scan') {
    const { t } = await getTranslation('fileScan')
    return t(($) => $['settings.title'], { ns: 'fileScan' })
  }

  const { t } = await getTranslation('navigation')
  if (section === 'provider') return t(($) => $['settings.provider'], { ns: 'navigation' })
  if (section === 'builtin') return t(($) => $['toolsPage.toolPlugin'], { ns: 'navigation' })
  if (section === 'custom-tool')
    return t(($) => $['settings.swaggerAPIAsTool'], { ns: 'navigation' })
  if (section === 'data-source') return t(($) => $['settings.dataSource'], { ns: 'navigation' })
  return t(($) => $['settings.customEndpoint'], { ns: 'navigation' })
}

export async function generateMetadata({
  params,
}: Pick<RouteMetadataArgs, 'params'>): Promise<RouteMetadata> {
  const target = getIntegrationRouteTargetBySlug(splitSplat(params['*']))
  const { t } = await getTranslation('navigation')
  const integrationsTitle = t(($) => $['mainNav.integrations'], { ns: 'navigation' })

  if (target.type !== 'section') return { title: integrationsTitle }

  return { title: `${await getIntegrationSectionTitle(target.section)} · ${integrationsTitle}` }
}

export default function IntegrationsRouteLayout({ children }: PropsWithChildren) {
  return children
}
