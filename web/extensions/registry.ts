import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { ComponentType } from 'react'
import type {
  DatasetSettingsSectionParams,
  ExtensionSlotMap,
  IntegrationSectionExtension,
} from './types'
import {
  activeExtensions,
  useBillingPlanCardOffer as useActiveBillingPlanCardOffer,
  useBillingPricingOfferEligibility as useActiveBillingPricingOfferEligibility,
  useDatasetSettingsSectionControllers as useActiveDatasetSettingsSectionControllers,
  useIntegrationSectionEnabledMap as useActiveIntegrationSectionEnabledMap,
  useIntegrationSectionNavEntries as useActiveIntegrationSectionNavEntries,
  useUploadScanFeedback as useActiveUploadScanFeedback,
} from 'virtual:dify-extensions'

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

export function hasExtensionSlot<K extends keyof ExtensionSlotMap>(slot: K): boolean {
  return activeExtensions.some((extension) => Boolean(extension.slots?.[slot]))
}

export function hasExtensionSupportChat(): boolean {
  return activeExtensions.some((extension) => Boolean(extension.openSupportChat))
}

export async function openExtensionSupportChat(
  deploymentEdition: DeploymentEdition,
): Promise<void> {
  for (const extension of activeExtensions) {
    if (extension.openSupportChat) {
      await extension.openSupportChat(deploymentEdition)
      return
    }
  }
}

export function getIntegrationSectionExtension(
  id: string,
): IntegrationSectionExtension | undefined {
  for (const extension of activeExtensions) {
    const match = extension.integrationSections?.find((section) => section.id === id)
    if (match) return match
  }
  return undefined
}

export function extensionExplainsMcpAuthorizeError(error: unknown): boolean {
  return activeExtensions.some((extension) => extension.explainsMcpAuthorizeError?.(error) === true)
}

export function useDatasetSettingsSectionControllers(params: DatasetSettingsSectionParams) {
  return useActiveDatasetSettingsSectionControllers(params)
}

export function useIntegrationSectionEnabledMap() {
  return useActiveIntegrationSectionEnabledMap()
}

export function useIntegrationSectionNavEntries() {
  return useActiveIntegrationSectionNavEntries()
}

export function useBillingPricingOfferEligibility(params: {
  canChangePlan: boolean
  currentCloudPlan: string | undefined
}) {
  return useActiveBillingPricingOfferEligibility(params)
}

export function useBillingPlanCardOffer(params: {
  eligible: boolean | undefined
  plan: 'sandbox' | 'professional' | 'team'
  planName: string
  billingInterval: 'month' | 'year'
  billingCycleLabel: string
}) {
  return useActiveBillingPlanCardOffer(params)
}

export function useUploadScanFeedback() {
  return useActiveUploadScanFeedback()
}
