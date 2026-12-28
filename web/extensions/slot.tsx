import type { ReactNode } from 'react'
import type { ExtensionSlotMap } from './types'
import { getExtensionSlotComponents } from './registry'

type ExtensionSlotProps<K extends keyof ExtensionSlotMap> = keyof ExtensionSlotMap[K] extends never
  ? { name: K; fallback?: ReactNode }
  : { name: K; fallback?: ReactNode } & ExtensionSlotMap[K]

export function ExtensionSlot<K extends keyof ExtensionSlotMap>(props: ExtensionSlotProps<K>) {
  const { name, fallback = null, ...rest } = props
  const entries = getExtensionSlotComponents(name)
  if (entries.length === 0) return fallback
  const slotProps = rest as unknown as ExtensionSlotMap[K]

  return (
    <>
      {entries.map(({ id, Component }) => (
        <Component key={id} {...slotProps} />
      ))}
    </>
  )
}
