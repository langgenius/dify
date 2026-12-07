'use client'

import type { ReactNode } from 'react'
import type { EventEmitterValue } from './event-emitter'
import { useEventEmitter } from 'ahooks'
import { EventEmitterContext } from './event-emitter'
import { ContextSelectorProvider } from './selector-provider'

type EventEmitterContextProviderProps = {
  children: ReactNode
}

export const EventEmitterContextProvider = ({ children }: EventEmitterContextProviderProps) => {
  const eventEmitter = useEventEmitter<EventEmitterValue>()

  return (
    <ContextSelectorProvider context={EventEmitterContext} value={{ eventEmitter }}>
      {children}
    </ContextSelectorProvider>
  )
}
