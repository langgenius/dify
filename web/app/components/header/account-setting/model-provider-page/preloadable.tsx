import type { ComponentType } from 'react'
import { noop } from 'es-toolkit/function'
import { createElement, lazy, useState } from 'react'

// React.lazy suspends on its first render even when the module is already loaded, so a preloaded
// component renders directly. The choice is fixed per mount to keep the component identity stable.
export function preloadable<Props extends object>(
  importComponent: () => Promise<{ default: ComponentType<Props> }>,
) {
  let Loaded: ComponentType<Props> | undefined

  const load = async () => {
    const component = await importComponent()
    Loaded = component.default
    return component
  }

  const Lazy = lazy(load)

  function Preloadable(props: Props) {
    const [Component] = useState<ComponentType<Props>>(() => Loaded ?? Lazy)
    return createElement(Component, props)
  }

  return Object.assign(Preloadable, {
    preload: () => {
      // A failed preload is silent: opening the component imports it again and reports the error.
      if (!Loaded) load().catch(noop)
    },
  })
}
