'use client'

import type { ReactNode } from 'react'
import type { Context } from 'use-context-selector'

type ContextSelectorProviderProps<T> = {
  context: Context<T>
  value: NoInfer<T>
  children?: ReactNode
}

/**
 * Renders a `use-context-selector` provider without triggering React 19 `<Context>` lint checks,
 * because `use-context-selector` contexts require their `.Provider` component rather than `<Ctx value={...}>`.
 */
export function ContextSelectorProvider<T>({
  context,
  value,
  children,
}: ContextSelectorProviderProps<T>) {
  const Provider = context.Provider
  return <Provider value={value}>{children}</Provider>
}
