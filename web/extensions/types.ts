import type {
  DifyWebExtension as BaseDifyWebExtension,
  IntegrationSectionExtension as BaseIntegrationSectionExtension,
  IntegrationSectionNavEntry as BaseIntegrationSectionNavEntry,
} from '@dify/web-sdk/contracts'
import type { IntegrationSection } from '@/app/components/integrations/routes'
import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'

export type IntegrationSectionNavEntry = BaseIntegrationSectionNavEntry<IntegrationSection>

export type IntegrationSectionExtension = BaseIntegrationSectionExtension<IntegrationSection>

export type DifyWebExtension = BaseDifyWebExtension<
  ConsoleQuery,
  ConsolePolicies,
  IntegrationSection
>
