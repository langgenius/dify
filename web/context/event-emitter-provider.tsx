import type { ReactNode } from 'react'
import type { EventEmitterValue } from './event-emitter'
import { useState } from 'react'
import { EventEmitter, EventEmitterContext } from './event-emitter'

type EventEmitterContextProviderProps = {
  children: ReactNode
}

export const EventEmitterContextProvider = ({ children }: EventEmitterContextProviderProps) => {
  const [eventEmitter] = useState(() => new EventEmitter<EventEmitterValue>())
  const value = { eventEmitter }

  return <EventEmitterContext value={value}>{children}</EventEmitterContext>
}
