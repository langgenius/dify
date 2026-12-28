declare module 'virtual:dify-extensions' {
  import type {
    AccountSettingTabEntry,
    AccountSettingTabExtension,
    BillingPlanCardOffer,
    BillingPricingOfferEligibility,
    DatasetSettingsSectionController,
    DatasetSettingsSectionExtension,
    DatasetSettingsSectionParams,
    UploadScanFeedback,
  } from '@dify/web-sdk/contracts'
  import type { DifyWebExtension, IntegrationSectionNavEntry } from '@/extensions/types'
  export const activeExtensions: readonly DifyWebExtension[]
  export function useIntegrationSectionEnabledMap(): Record<string, boolean>
  export function useIntegrationSectionNavEntries(): Array<{
    id: string
    entry: IntegrationSectionNavEntry
  }>
  export function useDatasetSettingsSectionControllers(
    params: DatasetSettingsSectionParams,
  ): Array<{
    ext: DatasetSettingsSectionExtension
    controller: DatasetSettingsSectionController
  }>
  export function useBillingPricingOfferEligibility(params: {
    canChangePlan: boolean
    currentCloudPlan: string | undefined
  }): BillingPricingOfferEligibility
  export function useBillingPlanCardOffer(params: {
    eligible: boolean | undefined
    plan: 'sandbox' | 'professional' | 'team'
    planName: string
    billingInterval: 'month' | 'year'
    billingCycleLabel: string
  }): BillingPlanCardOffer | null
  export function useUploadScanFeedback(): UploadScanFeedback | null
  export function useAccountSettingTabEntries(): Array<{
    ext: AccountSettingTabExtension
    entry: AccountSettingTabEntry
  }>
}

declare module 'virtual:dify-extension-routes' {
  import type { RouteMountPoint } from '@dify/web-sdk/contracts'
  import type { RouteObject } from 'react-router'
  export const extensionRoutesByMount: Partial<Record<RouteMountPoint, readonly RouteObject[]>>
}

declare module 'virtual:dify-extension-policies' {
  import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'
  export type ExtensionPolicyFactory = (query: ConsoleQuery) => Partial<ConsolePolicies>
  export const activeExtensionPolicies: readonly ExtensionPolicyFactory[]
}

declare module 'virtual:dify-extension-query-groups' {
  import type { QueryStateProvider } from 'nuqs-jotai'
  import type { ComponentProps } from 'react'
  export const activeExtensionQueryGroups: ComponentProps<typeof QueryStateProvider>['groups']
}
