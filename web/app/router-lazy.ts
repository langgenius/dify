import type { ComponentType, ReactNode } from 'react'
import type { RouteObject } from 'react-router'
import type { RouteHandle } from './route-handle'
import { createElement } from 'react'
import { RouteLayout, RoutePage } from './router-helpers'

type RouteModule<P> = { default: ComponentType<P> } & NonNullable<RouteHandle['metadataModule']>

type RouteOptions = Pick<RouteHandle, 'routeGroup'> & {
  /** Loads the sidebar shown next to the route, in parallel with the route itself. */
  detailSidebar?: () => Promise<ComponentType>
}

function createLazyRoute<P>(
  Wrapper: ComponentType<{ component: ComponentType<P> }>,
  importer: () => Promise<RouteModule<P>>,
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
          metadataModule: { generateMetadata, metadata },
        } satisfies RouteHandle,
      }
    },
  }
}

export function lazyPage(
  importer: () => Promise<RouteModule<object>>,
  options?: RouteOptions,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RoutePage, importer, options)
}

export function lazyLayout(
  importer: () => Promise<RouteModule<{ children: ReactNode }>>,
  options?: RouteOptions,
): Pick<RouteObject, 'lazy'> {
  return createLazyRoute(RouteLayout, importer, options)
}
