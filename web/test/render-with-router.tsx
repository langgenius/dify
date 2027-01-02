import type { ReactNode } from 'react'
import { render as renderBrowser } from 'vitest-browser-react'
import { createTestNavigation } from './navigation'

/**
 * `render` from `vitest-browser-react` inside a real router, for components that only need one.
 * Use `createTestNavigation` to set the URL or assert navigation.
 */
export function render(
  ui: ReactNode,
  { wrapper: Wrapper, ...options }: Parameters<typeof renderBrowser>[1] = {},
) {
  const { NavigationProvider } = createTestNavigation()
  return renderBrowser(ui, {
    ...options,
    wrapper: ({ children }) => (
      <NavigationProvider>{Wrapper ? <Wrapper>{children}</Wrapper> : children}</NavigationProvider>
    ),
  })
}
