'use client'

export {
  /**
   * Enables RTL behavior for Dify UI and Base UI components.
   * Doesn't render its own HTML element.
   *
   * Upstream: [Base UI Direction Provider](https://base-ui.com/react/utils/direction-provider)
   */
  DirectionProvider,
  useDirection,
} from '@base-ui/react/direction-provider'
export type { DirectionProviderProps, TextDirection } from '@base-ui/react/direction-provider'
