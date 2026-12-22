import type { ComponentType } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { Suspense } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'

/** Mounts a page at its real route, with an empty page at every other URL for redirects to land on. */
export function renderRoutePage(Page: ComponentType, { path, url }: { path: string; url: string }) {
  const router = createMemoryRouter(
    [
      { path, Component: Page, errorElement: <div role="alert">Route error</div> },
      { path: '*', element: null },
    ],
    { initialEntries: [url] },
  )
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(
    <QueryClientProvider client={queryClient}>
      <Suspense fallback={null}>
        <RouterProvider router={router} />
      </Suspense>
    </QueryClientProvider>,
  )

  return {
    /** The current URL, as `pathname + search`. */
    url: () => `${router.state.location.pathname}${router.state.location.search}`,
  }
}
