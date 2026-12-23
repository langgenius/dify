import type { ComponentType, LazyExoticComponent } from 'react'
import { noop } from 'es-toolkit/function'
import { createElement, lazy, useState } from 'react'

// React.lazy suspends on its first render even when the module is already loaded, so a preloaded
// component renders directly. The choice is fixed per mount to keep the component identity stable.
export function preloadable<Props extends object>(
  importComponent: () => Promise<{ default: ComponentType<Props> }>,
) {
  let Loaded: ComponentType<Props> | undefined
  let pending: Promise<{ default: ComponentType<Props> }> | undefined
  let Lazy: LazyExoticComponent<ComponentType<Props>>

  const load = () => {
    if (Loaded) return Promise.resolve({ default: Loaded })
    if (pending) return pending

    let settled = false
    const request = (async () => {
      try {
        const component = await importComponent()
        Loaded = component.default
        return component
      } catch (error) {
        // React.lazy caches a rejected promise forever, so replace it to allow retries.
        Lazy = lazy(load)
        throw error
      } finally {
        settled = true
        pending = undefined
      }
    })()

    if (!settled) pending = request
    return request
  }

  Lazy = lazy(load)

  function Preloadable(props: Props) {
    const [Component] = useState<ComponentType<Props>>(() => Loaded ?? Lazy)
    return createElement(Component, props)
  }

  return Object.assign(Preloadable, {
    isLoaded: () => Loaded !== undefined,
    preload: () => {
      if (!Loaded && !pending) void load().catch(noop)
    },
  })
}
