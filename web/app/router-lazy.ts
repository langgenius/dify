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

type RouteOptions = Pick<RouteHandle, 'routeGroup'> & {
  /** Loads the sidebar shown next to the route, in parallel with the route itself. */
  detailSidebar?: () => Promise<ComponentType>
}

function createLazyRoute<P, M>(
  Wrapper: ComponentType<{ component: ComponentType<P> }>,
  importer: () => Promise<RouteModule<P, M>>,
  { detailSidebar, ...handle }: RouteOptions = {},
): Pick<RouteObject, 'lazy'> {
  return {
    lazy: async () => {
      const [{ default: component, generateMetadata, metadata }, sidebar] = await Promise.all([
        importer(),
        detailSidebar?.(),
      ])
      function LazyRouteEntry() {
        return createElement(Wrapper, { component })
      }
      return {
        Component: LazyRouteEntry,
        handle: {
          ...handle,
          detailSidebar: sidebar,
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
  options?: RouteOptions,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RoutePage, importer, options)
}

export function lazyLayout<M = never>(
  importer: () => Promise<RouteModule<{ children: ReactNode }, M>>,
  options?: RouteOptions,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RouteLayout, importer, options)
}
