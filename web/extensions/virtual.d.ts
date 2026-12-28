declare module 'virtual:dify-extensions' {
  import type { DifyWebExtension } from '@/extensions/types'
  export const activeExtensions: readonly DifyWebExtension[]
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
