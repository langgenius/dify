import type { LogExportIdentityLabel as AgentLogExportIdentityLabel } from '@dify/contracts/api/console/agent/types.gen'
import type {
  AppDetailWithSite,
  AppMode,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import type {
  KnowledgeBasesConsentAnswer,
  McpAuthorizationResponse,
} from '@dify/contracts/api/console/mcp/types.gen'
import type {
  AccountSettingTabExtension as BaseAccountSettingTabExtension,
  DifyWebExtension as BaseDifyWebExtension,
  BaseExtensionSlotMap,
  IntegrationSectionExtension as BaseIntegrationSectionExtension,
  IntegrationSectionNavEntry as BaseIntegrationSectionNavEntry,
} from '@dify/web-sdk/contracts'
import type { ReactNode, RefObject } from 'react'
import type {
  LogFilterOptions as ConversationLogFilterOptions,
  QueryParam as ConversationLogQueryParam,
} from '@/app/components/app/log/log-filters'
import type {
  WorkflowLogFilterOptions,
  WorkflowLogQuery,
} from '@/app/components/app/workflow-log/log-filters'
import type { AppIconProps } from '@/app/components/base/app-icon'
import type { Resources } from '@/app/components/base/chat/chat/citation'
import type { DatasetCardItem } from '@/app/components/datasets/list/dataset-card/types'
import type { AccountSettingTab } from '@/app/components/header/account-setting/constants'
import type { IntegrationSection } from '@/app/components/integrations/routes'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'

export type ExtensionSlotMap = BaseExtensionSlotMap & {
  /** Global mounts rendered outside ConsoleContextProviders in ConsoleLayout (e.g. Zendesk widget). */
  'console.layout.mounts': Record<never, never>
  /** Global overlays/notifications mounted inside ConsoleGlobalMounts. */
  'console.global.mounts': Record<never, never>
  /** External service sync hooks mounted inside ExternalServiceSync. */
  'console.external-service-sync': Record<never, never>
  /** Optional support trigger rendered in the main navigation sidebar. */
  'main-nav.support-trigger': {
    compact: boolean
    showDivider: boolean
  }
  /** Network access control entry button on app/agent access pages. */
  'access-point.network-access': {
    appId: string
    appMode: AppMode
    appIcon: AppIconProps['icon']
    canEditBinding: boolean
    isPublished: boolean
  }
  /** Conversation log export dialog button. */
  'logs.conversation.export': {
    appId: string
    appName: string
    appMode: AppDetailWithSite['mode']
    currentQueryParams: ConversationLogQueryParam
    filterOptions: ConversationLogFilterOptions
    identityOptions: LogExportIdentityLabel[]
    planState: CloudSandboxPlanState
    timezone: string
  }
  /** Workflow log export dialog button. */
  'logs.workflow.export': {
    appId: string
    appName: string
    currentQueryParams: WorkflowLogQuery
    filterOptions: WorkflowLogFilterOptions
    identityOptions: LogExportIdentityLabel[]
    planState: CloudSandboxPlanState
    timezone: string
  }
  /** Agent log export dialog button. */
  'logs.agent.export': {
    agentId: string
    initialFilters: {
      period: string
      customRange?: { start: string; end: string }
      sources: string[]
      identities: AgentLogExportIdentityLabel[]
    }
    periodOptions: Array<{ value: string; label: string }>
    buildQuery: (
      filters: {
        period: string
        customRange?: { start: string; end: string }
        sources: string[]
        identities: AgentLogExportIdentityLabel[]
      },
      timezone: string,
      now?: number,
    ) => {
      account_ids?: string[]
      end?: string
      end_user_ids?: string[]
      sources?: string[]
      start?: string
    }
    renderSourcePicker: (props: {
      value: string[]
      onValueChange: (sources: string[]) => void
    }) => ReactNode
    resolveSourceNames: (sourceIds: readonly string[]) => string[]
    identityOptions: AgentLogExportIdentityLabel[]
    planState: CloudSandboxPlanState
    timezone: string
  }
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

export type AccountSettingTabExtension = BaseAccountSettingTabExtension<AccountSettingTab>

export type DifyWebExtension = BaseDifyWebExtension<
  ConsoleQuery,
  ConsolePolicies,
  IntegrationSection,
  ExtensionSlotMap,
  AccountSettingTab
>
