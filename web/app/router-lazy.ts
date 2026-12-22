import type { ComponentType, ReactNode } from 'react'
import type { RouteObject } from 'react-router'
import type { RouteHandle } from '@/next/navigation'
import { createElement } from 'react'
import { RouteLayout, RoutePage } from './router-helpers'

type RouteModule<P, M> = {
  default: ComponentType<P>
  metadata?: unknown
  generateMetadata?: (args: M) => unknown
}

function createLazyRoute<P, M>(
  Wrapper: ComponentType<{ component: ComponentType<P> }>,
  importer: () => Promise<RouteModule<P, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return {
    lazy: async () => {
      const { default: component, generateMetadata, metadata } = await importer()
      function LazyRouteEntry() {
        return createElement(Wrapper, { component })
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

export function lazyPage<M = never>(
  importer: () => Promise<RouteModule<object, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RoutePage, importer, handleExtras)
}

export function lazyLayout<M = never>(
  importer: () => Promise<RouteModule<{ children: ReactNode }, M>>,
  handleExtras?: Omit<RouteHandle, 'metadataModule'>,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RouteLayout, importer, handleExtras)
}
