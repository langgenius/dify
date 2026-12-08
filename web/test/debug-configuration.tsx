import type { ReactElement, ReactNode } from 'react'
import { render } from '@testing-library/react'
import DebugConfigurationContext from '@/context/debug-configuration'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { createDebugConfigurationFixture } from '@/test/fixtures/debug-configuration'

export function renderWithDebugConfiguration(
  ui: ReactElement,
  overrides: Parameters<typeof createDebugConfigurationFixture>[0] = {},
) {
  const value = createDebugConfigurationFixture(overrides)
  return render(ui, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ContextSelectorProvider context={DebugConfigurationContext} value={value}>
        {children}
      </ContextSelectorProvider>
    ),
  })
}
