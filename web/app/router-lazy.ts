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

export function lazyPage<P = Record<string, never>, M = never>(
  importer: () => Promise<RouteModule<P, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return {
    lazy: async () => {
      const { default: Component, generateMetadata, metadata } = await importer()
      const entryComponent = Component as unknown as RouteEntryComponent
      function LazyRoutePage() {
        return createElement(RoutePageAdapter, { component: entryComponent })
      }
      return {
        Component: LazyRoutePage,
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

export function lazyLayout<P = Record<string, never>, M = never>(
  importer: () => Promise<RouteModule<P, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return {
    lazy: async () => {
      const { default: Component, generateMetadata, metadata } = await importer()
      const entryComponent = Component as unknown as RouteEntryComponent
      function LazyRouteLayout() {
        return createElement(RouteLayoutAdapter, { component: entryComponent })
      }
      return {
        Component: LazyRouteLayout,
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
