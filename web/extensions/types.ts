import type { ComponentType, ReactNode } from 'react'
import type { RouteObject } from 'react-router'
import type { DifyExtensionId } from './catalog'
import type { IntegrationSidebarNavItemData } from '@/app/components/integrations/sidebar-nav-item'
import type { ConsolePolicies, ConsoleQuery } from '@/service/console/policies/types'

export type RouteMountPoint = 'standalone' | 'console' | 'console.datasets'

export type ExtensionSlotMap = {
  /** Overlay/modal content mounted at the top of the Apps list page. */
  'apps.list.overlay': Record<never, never>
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

export type DatasetSettingsSectionController = {
  active: boolean
  isSaving: boolean
  /** Saves this section before the host form submits. Return `false` to abort host save. */
  save: () => Promise<boolean>
}

export type DatasetSettingsSectionExtension = {
  id: string
  useController: (params: {
    datasetId: string
    isExternalProvider: boolean
    readonly: boolean
  }) => DatasetSettingsSectionController
  Component: ComponentType<{
    controller: DatasetSettingsSectionController
  }>
}

export type DifyWebExtension = {
  id: DifyExtensionId
  routes?: Partial<Record<RouteMountPoint, readonly RouteObject[]>>
  slots?: {
    [K in keyof ExtensionSlotMap]?: ComponentType<ExtensionSlotMap[K]>
  }
  integrationSections?: readonly IntegrationSectionExtension[]
  datasetSettingsSections?: readonly DatasetSettingsSectionExtension[]
  queryPolicies?: (query: ConsoleQuery) => Partial<ConsolePolicies>
}
