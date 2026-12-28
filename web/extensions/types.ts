import type {
  KnowledgeBasesConsentAnswer,
  McpAuthorizationResponse,
} from '@dify/contracts/api/console/mcp/types.gen'
import type {
  DifyWebExtension as BaseDifyWebExtension,
  BaseExtensionSlotMap,
  IntegrationSectionExtension as BaseIntegrationSectionExtension,
  IntegrationSectionNavEntry as BaseIntegrationSectionNavEntry,
} from '@dify/web-sdk/contracts'
import type { ReactNode, RefObject } from 'react'
import type { Resources } from '@/app/components/base/chat/chat/citation'
import type { DatasetCardItem } from '@/app/components/datasets/list/dataset-card/types'
import type { IntegrationSection } from '@/app/components/integrations/routes'
import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'

export type ExtensionSlotMap = BaseExtensionSlotMap & {
  /** Replaces the datasets list root shell when KnowledgeFS / New RAG is installed. */
  'datasets.list.root': {
    legacyList: ReactNode
  }
  /** Optional top menu item(s) in a legacy dataset card's operations menu. */
  'datasets.card.menu-top': {
    dataset: DatasetCardItem
    triggerRef: RefObject<HTMLButtonElement | null>
    canEdit: boolean
  }
  /** Open-document action for a KnowledgeFS citation source in chat popups. */
  'chat.citation.knowledge-fs-action': {
    source: Resources['sources'][number]
    className: string
  }
  /** Knowledge-base consent selector on the MCP authorization page. */
  'mcp.authorize.knowledge-consent': {
    data: NonNullable<McpAuthorizationResponse['knowledge_bases']>
    value: KnowledgeBasesConsentAnswer | undefined
    onChange: (value: KnowledgeBasesConsentAnswer | undefined) => void
    disabled: boolean
    error: unknown
  }
}

export type IntegrationSectionNavEntry = BaseIntegrationSectionNavEntry<IntegrationSection>

export type IntegrationSectionExtension = BaseIntegrationSectionExtension<IntegrationSection>

export type DifyWebExtension = BaseDifyWebExtension<
  ConsoleQuery,
  ConsolePolicies,
  IntegrationSection,
  ExtensionSlotMap
>
