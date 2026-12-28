import type { ComponentType } from 'react'
import type { RouteObject } from 'react-router'
import type {
  DifyWebExtension,
  ExtensionSlotMap,
  IntegrationSectionExtension,
  RouteMountPoint,
} from './types'
import {
  activeExtensions,
  useDatasetSettingsSectionControllers as useActiveDatasetSettingsSectionControllers,
  useIntegrationSectionEnabledMap as useActiveIntegrationSectionEnabledMap,
  useIntegrationSectionNavEntries as useActiveIntegrationSectionNavEntries,
} from 'virtual:dify-extensions'

export function getActiveExtensions(): readonly DifyWebExtension[] {
  return activeExtensions
}

export function getExtensionRoutes(mount: RouteMountPoint): RouteObject[] {
  return activeExtensions.flatMap((extension) => [...(extension.routes?.[mount] ?? [])])
}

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
  for (const extension of activeExtensions) {
    const match = extension.integrationSections?.find((section) => section.id === id)
    if (match) return match
  }
  return undefined
}

export function useDatasetSettingsSectionControllers(params: {
  datasetId: string
  isExternalProvider: boolean
  readonly: boolean
}) {
  return useActiveDatasetSettingsSectionControllers(params)
}

export function useIntegrationSectionEnabledMap() {
  return useActiveIntegrationSectionEnabledMap()
}

export function useIntegrationSectionNavEntries() {
  return useActiveIntegrationSectionNavEntries()
}
