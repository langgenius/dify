import type { ExtensionSlotMap } from '@dify/web-sdk/contracts'
import { getExtensionSlotComponents } from './registry'

type ExtensionSlotProps<K extends keyof ExtensionSlotMap> = keyof ExtensionSlotMap[K] extends never
  ? { name: K }
  : { name: K } & ExtensionSlotMap[K]

export function ExtensionSlot<K extends keyof ExtensionSlotMap>(props: ExtensionSlotProps<K>) {
  const { name, ...rest } = props
  const entries = getExtensionSlotComponents(name)
  if (entries.length === 0) return null
  const slotProps = rest as unknown as ExtensionSlotMap[K]

  return (
    <>
      {entries.map(({ id, Component }) => (
        <Component key={id} {...slotProps} />
      ))}
    </>
  )
}
