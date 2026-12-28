import type {
  AccountSettingTabEntry,
  BillingPlanCardOffer,
  BillingPricingOfferEligibility,
  DatasetSettingsSectionController,
  DatasetSettingsSectionExtension,
  DatasetSettingsSectionParams,
  UploadScanFeedback,
} from '@dify/web-sdk/contracts'
import type { ComponentType } from 'react'
import type {
  AccountSettingTabExtension,
  ExtensionSlotMap,
  IntegrationSectionExtension,
  IntegrationSectionNavEntry,
} from './types'
import { activeExtensions } from 'virtual:dify-extensions'

const NOOP_OFFER_ELIGIBILITY: BillingPricingOfferEligibility = {
  eligible: false,
  isError: false,
  refetch: () => {},
}

// `activeExtensions` is a build-time constant list from `virtual:dify-extensions`, so flattening
// each extension point once at module load keeps React hook call counts and order strictly fixed.
const integrationSections = activeExtensions.flatMap((ext) => ext.integrationSections ?? [])
const datasetSettingsSections = activeExtensions.flatMap((ext) => ext.datasetSettingsSections ?? [])
const accountSettingTabs = activeExtensions.flatMap((ext) => ext.accountSettingTabs ?? [])
const billingPricingOffers = activeExtensions.flatMap((ext) =>
  ext.billingPricingOffer ? [ext.billingPricingOffer] : [],
)
const uploadScanFeedbacks = activeExtensions.flatMap((ext) =>
  ext.uploadScanFeedback ? [ext.uploadScanFeedback] : [],
)

export function getExtensionSlotComponents<K extends keyof ExtensionSlotMap>(
  slot: K,
): Array<{ id: string; Component: ComponentType<ExtensionSlotMap[K]> }> {
  const entries: Array<{ id: string; Component: ComponentType<ExtensionSlotMap[K]> }> = []
  for (const extension of activeExtensions) {
    const Component = extension.slots?.[slot]
    if (Component) entries.push({ id: extension.id, Component })
  }
  return entries
}

export function getIntegrationSectionExtension(
  id: string,
): IntegrationSectionExtension | undefined {
  return integrationSections.find((section) => section.id === id)
}

export function extensionExplainsMcpAuthorizeError(error: unknown): boolean {
  return activeExtensions.some((extension) => extension.explainsMcpAuthorizeError?.(error) === true)
}

export function useDatasetSettingsSectionControllers(
  params: DatasetSettingsSectionParams,
): Array<{ ext: DatasetSettingsSectionExtension; controller: DatasetSettingsSectionController }> {
  const result: Array<{
    ext: DatasetSettingsSectionExtension
    controller: DatasetSettingsSectionController
  }> = []
  for (const ext of datasetSettingsSections) {
    const controller = ext.useController(params)
    if (controller) result.push({ ext, controller })
  }
  return result
}

export function useIntegrationSectionEnabledMap(): Record<string, boolean> {
  const result: Record<string, boolean> = {}
  for (const section of integrationSections) {
    result[section.id] = Boolean(section.useEnabled())
  }
  return result
}

export function useIntegrationSectionNavEntries(): Array<{
  id: string
  entry: IntegrationSectionNavEntry
}> {
  const result: Array<{ id: string; entry: IntegrationSectionNavEntry }> = []
  for (const section of integrationSections) {
    const entry = section.useNavEntry()
    if (entry) result.push({ id: section.id, entry })
  }
  return result
}

export function useBillingPricingOfferEligibility(params: {
  canChangePlan: boolean
  currentCloudPlan: string | undefined
}): BillingPricingOfferEligibility {
  let resolved: BillingPricingOfferEligibility | null = null
  for (const offer of billingPricingOffers) {
    const candidate = offer.useEligibility(params)
    if (resolved === null) resolved = candidate
  }
  return resolved ?? NOOP_OFFER_ELIGIBILITY
}

export function useBillingPlanCardOffer(params: {
  eligible: boolean | undefined
  plan: 'sandbox' | 'professional' | 'team'
  planName: string
  billingInterval: 'month' | 'year'
  billingCycleLabel: string
}): BillingPlanCardOffer | null {
  let resolved: BillingPlanCardOffer | null = null
  for (const offer of billingPricingOffers) {
    const candidate = offer.usePlanCardOffer(params)
    if (resolved === null && candidate !== null) resolved = candidate
  }
  return resolved
}

export function useUploadScanFeedback(): UploadScanFeedback | null {
  let resolved: UploadScanFeedback | null = null
  for (const provider of uploadScanFeedbacks) {
    const candidate = provider.useFeedback()
    if (resolved === null) resolved = candidate
  }
  return resolved
}

export function useAccountSettingTabEntries(): Array<{
  ext: AccountSettingTabExtension
  entry: AccountSettingTabEntry
}> {
  const result: Array<{ ext: AccountSettingTabExtension; entry: AccountSettingTabEntry }> = []
  for (const ext of accountSettingTabs) {
    const entry = ext.useEntry()
    if (entry) result.push({ ext, entry })
  }
  return result
}
