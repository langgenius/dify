import type { ComponentType, ReactNode } from 'react'
import type { RouteObject } from 'react-router'

export type DifyExtensionId = string

export type RouteMountPoint = 'standalone' | 'console' | 'console.datasets'

export type BaseExtensionSlotMap = {
  /** Overlay/modal content mounted at the top of the Apps list page. */
  'apps.list.overlay': Record<never, never>
  /** Extra action buttons rendered in the billing plan summary card header. */
  'billing.plan.actions': Record<never, never>
}

export type ExtensionSlotMap = BaseExtensionSlotMap

export type IntegrationNavIconComponent = ComponentType<{ className?: string }>

export type IntegrationSidebarNavItemData<TSection extends string = string> = {
  icon: IntegrationNavIconComponent | string
  iconClassName?: string
  label: string
  section: TSection
  stepByStepTourTarget?: string
}

export type IntegrationSectionLayoutRenderer = (slots: {
  body: ReactNode
  toolbar: ReactNode
}) => ReactNode

export type IntegrationSectionNavEntry<TSection extends string = string> = {
  item: IntegrationSidebarNavItemData<TSection>
  header: {
    title: string
    description: string
  }
}

export type IntegrationSectionExtension<TSection extends string = string> = {
  id: string
  /** Relative path segment under `/integrations/`, e.g. `'file-scan'`. */
  pathSegment: string
  useEnabled: () => boolean
  useNavEntry: () => IntegrationSectionNavEntry<TSection> | null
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

export type AccountSettingTabExtension<TTabId extends string = string> = {
  id: TTabId
  /** Tab ID to insert after in the workspace settings group. */
  afterTab: TTabId
  useEntry: () => AccountSettingTabEntry
  Component: ComponentType
}

export type DifyWebExtension<
  TQuery = unknown,
  TPolicies extends Record<string, unknown> = Record<string, unknown>,
  TIntegrationSection extends string = string,
  TSlotMap extends Record<string, Record<string, unknown>> = BaseExtensionSlotMap,
  TAccountSettingTab extends string = string,
> = {
  id: DifyExtensionId
  routes?: Partial<Record<RouteMountPoint, readonly RouteObject[]>>
  slots?: {
    [K in keyof TSlotMap]?: ComponentType<TSlotMap[K]>
  }
  accountSettingTabs?: readonly AccountSettingTabExtension<TAccountSettingTab>[]
  integrationSections?: readonly IntegrationSectionExtension<TIntegrationSection>[]
  datasetSettingsSections?: readonly DatasetSettingsSectionExtension[]
  billingPricingOffer?: BillingPricingOfferExtension
  uploadScanFeedback?: UploadScanFeedbackExtension
  explainsMcpAuthorizeError?: (error: unknown) => boolean
  queryPolicies?: (query: TQuery) => Partial<TPolicies>
}
