import type { ComponentType, ReactNode } from 'react'
import type { RouteObject } from 'react-router'
import type { RouteEntryComponent } from './router-helpers'
import type { RouteHandle } from '@/next/navigation'
import { createElement } from 'react'
import { RouteLayoutAdapter, RoutePageAdapter } from './router-helpers'

type RouteModule<P, M> = {
  default: ComponentType<P> | ((props: P) => Promise<ReactNode | void>)
  metadata?: unknown
  generateMetadata?: (args: M) => unknown
}

function createLazyRoute<P, M>(
  Adapter: ComponentType<{ component: RouteEntryComponent }>,
  importer: () => Promise<RouteModule<P, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return {
    lazy: async () => {
      const { default: Component, generateMetadata, metadata } = await importer()
      const entryComponent = Component as unknown as RouteEntryComponent
      function LazyRouteEntry() {
        return createElement(Adapter, { component: entryComponent })
      }
      return {
        Component: LazyRouteEntry,
        handle: {
          ...handleExtras,
          metadataModule: {
            generateMetadata: generateMetadata as
              | ((args: Record<string, unknown>) => unknown)
              | undefined,
            metadata,
          },
        } satisfies RouteHandle,
      }
    },
  }
}

export function lazyPage<P = Record<string, never>, M = never>(
  importer: () => Promise<RouteModule<P, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RoutePageAdapter, importer, handleExtras)
}

export function lazyLayout<P = Record<string, never>, M = never>(
  importer: () => Promise<RouteModule<P, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RouteLayoutAdapter, importer, handleExtras)
}
