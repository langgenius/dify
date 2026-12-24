import type * as React from 'react'
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from '@tanstack/react-router'
import { render } from 'vitest-browser-react'

async function renderWithRouter(ui: React.ReactNode, initialPath = '/components/dialog') {
  const rootRoute = createRootRoute({
    component: () => (
      <div id="app" className="h-dvh overflow-y-auto">
        {ui}
        <Outlet />
      </div>
    ),
  })
  const pageRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '/$section/$slug',
    component: () => <h1 tabIndex={-1}>Page</h1>,
  })
  const indexRoute = createRoute({ getParentRoute: () => rootRoute, path: '/' })
  const router = createRouter({
    routeTree: rootRoute.addChildren([indexRoute, pageRoute]),
    history: createMemoryHistory({ initialEntries: [initialPath] }),
  })
  await router.load()
  const screen = await render(<RouterProvider router={router} />)
  return { screen, router }
}

export { renderWithRouter }
