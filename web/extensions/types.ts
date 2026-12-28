import type {
  KnowledgeBasesConsentAnswer,
  McpAuthorizationResponse,
} from '@dify/contracts/api/console/mcp/types.gen'
import type { ComponentType, ReactNode, RefObject } from 'react'
import type { RouteObject } from 'react-router'
import type { DifyExtensionId } from './catalog'
import type { Resources } from '@/app/components/base/chat/chat/citation'
import type { DatasetCardItem } from '@/app/components/datasets/list/dataset-card/types'
import type { IntegrationSidebarNavItemData } from '@/app/components/integrations/sidebar-nav-item'
import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'

export type RouteMountPoint = 'standalone' | 'console' | 'console.datasets'

export type ExtensionSlotMap = {
  /** Overlay/modal content mounted at the top of the Apps list page. */
  'apps.list.overlay': Record<never, never>
  /** Extra action buttons rendered in the billing plan summary card header. */
  'billing.plan.actions': Record<never, never>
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

export type DifyWebExtension = {
  id: DifyExtensionId
  routes?: Partial<Record<RouteMountPoint, readonly RouteObject[]>>
  slots?: {
    [K in keyof ExtensionSlotMap]?: ComponentType<ExtensionSlotMap[K]>
  }
  integrationSections?: readonly IntegrationSectionExtension[]
  datasetSettingsSections?: readonly DatasetSettingsSectionExtension[]
  billingPricingOffer?: BillingPricingOfferExtension
  uploadScanFeedback?: UploadScanFeedbackExtension
  explainsMcpAuthorizeError?: (error: unknown) => boolean
  queryPolicies?: (query: ConsoleQuery) => Partial<ConsolePolicies>
}
