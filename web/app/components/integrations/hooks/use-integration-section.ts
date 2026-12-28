import type { IntegrationSection } from '@/app/components/integrations/routes'
import { parseAsStringLiteral, useQueryState } from 'nuqs'
import {
  INTEGRATION_SECTION_VALUES,
  sectionByToolCategory,
  TOOL_CATEGORY_VALUES,
} from '@/app/components/integrations/routes'
import { useIntegrationSectionEnabledMap } from '@/extensions/registry'

const parseAsIntegrationSection = parseAsStringLiteral(INTEGRATION_SECTION_VALUES)
const parseAsToolCategory = parseAsStringLiteral(TOOL_CATEGORY_VALUES)

const BUILTIN_INTEGRATION_SECTIONS = new Set<IntegrationSection>([
  'provider',
  'builtin',
  'mcp',
  'custom-tool',
  'workflow-tool',
  'data-source',
  'custom-endpoint',
  'trigger',
  'agent-strategy',
  'extension',
])

export function useIntegrationSection(routeSection?: IntegrationSection) {
  const [sectionParam] = useQueryState('section', parseAsIntegrationSection)
  const [categoryParam] = useQueryState('category', parseAsToolCategory)

  const extensionEnabledMap = useIntegrationSectionEnabledMap()
  const section =
    routeSection ??
    sectionParam ??
    (categoryParam ? sectionByToolCategory[categoryParam] : 'provider')

  if (!BUILTIN_INTEGRATION_SECTIONS.has(section) && !extensionEnabledMap[section]) return 'provider'
  return section
}
