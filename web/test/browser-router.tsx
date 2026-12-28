import type { ReactNode } from 'react'
import { NuqsAdapter } from 'nuqs/adapters/react-router/v8'
import { createContext } from 'react'
import { createBrowserRouter, RouterProvider } from 'react-router'
import { onTestFinished } from 'vite-plus/test'

const ContentContext = createContext<ReactNode>(null)

/**
 * The production router and nuqs adapter on the real `window.history`, for behavior that depends on
 * how URL writes, route navigations, and Back and Forward interact. `createTestNavigation` records
 * navigations without writing history, so it cannot show that a reader missed a URL change.
 *
 * Every URL shows the same content, so the component stays mounted when it navigates.
 */
export function createBrowserRouterWrapper(url: string) {
  const originalUrl = window.location.href
  window.history.replaceState(null, '', url)
  const router = createBrowserRouter([
    {
      path: '*',
      element: (
        <NuqsAdapter>
          <ContentContext.Consumer>{(content) => content}</ContentContext.Consumer>
        </NuqsAdapter>
      ),
    },
  ])
  onTestFinished(() => {
    router.dispose()
    window.history.replaceState(null, '', originalUrl)
  })

  return {
    router,
    wrapper: ({ children }: { children: ReactNode }) => (
      <ContentContext value={children}>
        <RouterProvider router={router} />
      </ContentContext>
    ),
  }
}
