import type { ReactNode } from 'react'
import type { EventEmitterValue } from './event-emitter'
import { useMemo, useState } from 'react'
import { EventEmitter, EventEmitterContext } from './event-emitter'

type EventEmitterContextProviderProps = {
  children: ReactNode
}

export const EventEmitterContextProvider = ({ children }: EventEmitterContextProviderProps) => {
  const [eventEmitter] = useState(() => new EventEmitter<EventEmitterValue>())
  const value = useMemo(() => ({ eventEmitter }), [eventEmitter])

  return <EventEmitterContext value={value}>{children}</EventEmitterContext>
}
