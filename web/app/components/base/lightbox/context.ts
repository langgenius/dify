import { createContext, use } from 'react'

export type LightboxItem = {
  /** Identifies the image. A `LightboxTrigger` with the same value opens it. */
  value: string
  src: string
  /** The file name, shown under the image and used for downloads. */
  name?: string
  /** The file size in bytes, shown beside the name. */
  size?: number
}

type LightboxValueChangeDetails =
  | { reason: 'trigger-press' | 'previous-press' | 'next-press'; event: MouseEvent }
  | { reason: 'keyboard'; event: KeyboardEvent }

export type LightboxValueChangeHandler = (
  value: LightboxItem['value'],
  eventDetails: LightboxValueChangeDetails,
) => void

export type LightboxContextValue = {
  items: LightboxItem[]
  /** The position of the image on show, or -1 when there is none. */
  index: number
  setValue: LightboxValueChangeHandler
  close: () => void
}

export const LightboxContext = createContext<LightboxContextValue | null>(null)

export function useLightboxContext() {
  const context = use(LightboxContext)
  if (!context) throw new Error('Lightbox parts must be rendered inside <Lightbox>.')
  return context
}
