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
import type { ComponentType, ReactNode, RefObject } from 'react'
import type { RouteObject } from 'react-router'
import type { DifyExtensionId } from './catalog'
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
import type { IntegrationSidebarNavItemData } from '@/app/components/integrations/sidebar-nav-item'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'

export type RouteMountPoint = 'standalone' | 'console' | 'console.datasets'

export type ExtensionSlotMap = {
  /** Overlay/modal content mounted at the top of the Apps list page. */
  'apps.list.overlay': Record<never, never>
  /** Extra action buttons rendered in the billing plan summary card header. */
  'billing.plan.actions': Record<never, never>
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

export type IntegrationSectionLayoutRenderer = (slots: {
  body: ReactNode
  toolbar: ReactNode
}) => ReactNode

export type IntegrationSectionNavEntry = {
  item: IntegrationSidebarNavItemData
  header: {
    title: string
    description: string
  }
}

export type IntegrationSectionExtension = {
  id: string
  /** Relative path segment under `/integrations/`, e.g. `'file-scan'`. */
  pathSegment: string
  useEnabled: () => boolean
  useNavEntry: () => IntegrationSectionNavEntry | null
  Component: ComponentType<{
    layout: IntegrationSectionLayoutRenderer
  }>
}

export type DatasetSettingsSectionParams = {
  active?: boolean
  datasetId: string
  isExternalProvider: boolean
  product?: 'dataset' | 'knowledge-fs'
  readonly: boolean
}

export type DatasetSettingsSectionController = {
  active: boolean
  dirty: boolean
  isSaving: boolean
  reset: () => void
  /** Saves this section before the host form submits. Return `false` to abort host save. */
  save: () => Promise<boolean>
}

export type DatasetSettingsSectionExtension = {
  id: string
  useController: (params: DatasetSettingsSectionParams) => DatasetSettingsSectionController
  Component: ComponentType<{
    controller: DatasetSettingsSectionController
  }>
}

export type BillingPricingOfferEligibility = {
  /** Whether the workspace is eligible for an alternate discount offer (`undefined` while loading). */
  eligible: boolean | undefined
  isError: boolean
  refetch: () => void
}

export type BillingPlanCardOffer = {
  /** Replaces the plan button label when this plan/interval directly applies the offer. */
  primaryButtonLabel?: string
  /** Notice shown beneath the plan button when this plan/interval does not support the offer. */
  unsupportedNotice?: string
  /** Confirmation dialog shown when the user picks a plan that does not support the offer. */
  confirmDialog?: {
    title: string
    description: string
    proceedWithSelectedLabel: string
    switchToOfferLabel: string
    offerPlan: 'professional' | 'team'
    offerInterval: 'month' | 'year'
  }
}

export type BillingPricingOfferExtension = {
  useEligibility: (params: {
    canChangePlan: boolean
    currentCloudPlan: string | undefined
  }) => BillingPricingOfferEligibility
  usePlanCardOffer: (params: {
    eligible: boolean | undefined
    plan: 'sandbox' | 'professional' | 'team'
    planName: string
    billingInterval: 'month' | 'year'
    billingCycleLabel: string
  }) => BillingPlanCardOffer | null
}

export type UploadScanFailureInfo = {
  code: string
  fileName: string
  retryable: boolean
  threats: readonly string[]
}

export type UploadScanFeedback = {
  scanningLabel: string
  someFilesNotAddedLabel: string
  formatFailure: (failure: UploadScanFailureInfo) => string
  retryFileLabel: (fileName: string) => string
}

export type UploadScanFeedbackExtension = {
  useFeedback: () => UploadScanFeedback
}

export type AccountSettingTabEntry = {
  visible: boolean
  name: string
  title?: string
  description?: string
  iconClassName: string
  activeIconClassName: string
}

export type AccountSettingTabExtension = {
  id: AccountSettingTab
  /** Tab ID to insert after in the workspace settings group. */
  afterTab: AccountSettingTab
  useEntry: () => AccountSettingTabEntry
  Component: ComponentType
}

export type DifyWebExtension = {
  id: DifyExtensionId
  routes?: Partial<Record<RouteMountPoint, readonly RouteObject[]>>
  slots?: {
    [K in keyof ExtensionSlotMap]?: ComponentType<ExtensionSlotMap[K]>
  }
  accountSettingTabs?: readonly AccountSettingTabExtension[]
  integrationSections?: readonly IntegrationSectionExtension[]
  datasetSettingsSections?: readonly DatasetSettingsSectionExtension[]
  billingPricingOffer?: BillingPricingOfferExtension
  uploadScanFeedback?: UploadScanFeedbackExtension
  explainsMcpAuthorizeError?: (error: unknown) => boolean
  queryPolicies?: (query: ConsoleQuery) => Partial<ConsolePolicies>
}
