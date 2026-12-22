import { createContext } from 'react'

export type NavigateOptions = {
  scroll?: boolean
}

export type AppRouterInstance = {
  back: () => void
  forward: () => void
  push: (href: string, options?: NavigateOptions) => void
  replace: (href: string, options?: NavigateOptions) => void
  prefetch: (href: string) => void
}

export type RouteParams = Record<string, string | string[] | undefined>

export class ReadonlyURLSearchParams extends URLSearchParams {
  override append(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }

  override delete(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }

  override set(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }

  override sort(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }
}

export const StandaloneRouterContext = createContext<Partial<AppRouterInstance> | null>(null)
