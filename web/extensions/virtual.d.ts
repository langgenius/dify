declare module 'virtual:dify-extensions' {
  import type {
    DatasetSettingsSectionController,
    DatasetSettingsSectionExtension,
    DifyWebExtension,
    IntegrationSectionNavEntry,
  } from '@/extensions/types'
  export const activeExtensions: readonly DifyWebExtension[]
  export function useIntegrationSectionEnabledMap(): Record<string, boolean>
  export function useIntegrationSectionNavEntries(): Array<{
    id: string
    entry: IntegrationSectionNavEntry
  }>
  export function useDatasetSettingsSectionControllers(params: {
    datasetId: string
    isExternalProvider: boolean
    readonly: boolean
  }): Array<{
    ext: DatasetSettingsSectionExtension
    controller: DatasetSettingsSectionController
  }>
}

declare module 'virtual:dify-extension-routes' {
  import type { RouteObject } from 'react-router'
  import type { RouteMountPoint } from '@/extensions/types'
  export const extensionRoutesByMount: Partial<Record<RouteMountPoint, readonly RouteObject[]>>
}

declare module 'virtual:dify-extension-policies' {
  import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'
  export type ExtensionPolicyFactory = (query: ConsoleQuery) => Partial<ConsolePolicies>
  export const activeExtensionPolicies: readonly ExtensionPolicyFactory[]
}
