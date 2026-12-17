'use client'

import { useEffect, useEffectEvent } from 'react'
import { createContext, useContextSelector } from 'use-context-selector'

type Subscription<T> = (val: T) => void

function useEmitterSubscription<T>(emitter: EventEmitter<T> | null, callback: Subscription<T>) {
  const onEvent = useEffectEvent(callback)
  useEffect(() => emitter?.subscribe((val) => onEvent(val)), [emitter])
}

export class EventEmitter<T> {
  private subscriptions = new Set<Subscription<T>>()

  emit = (val: T) => {
    for (const subscription of this.subscriptions) {
      subscription(val)
    }
  }

  subscribe(subscription: Subscription<T>) {
    this.subscriptions.add(subscription)
    return () => {
      this.subscriptions.delete(subscription)
    }
  }

  useSubscription: (callback: Subscription<T>) => void

  constructor() {
    const useSubscription = (callback: Subscription<T>) => {
      useEmitterSubscription(this, callback)
    }
    this.useSubscription = useSubscription
  }
}

/**
 * Typed event object emitted via the shared EventEmitter.
 * Covers workflow updates, prompt-editor commands, DSL export checks, etc.
 */
type EventEmitterMessage = {
  type: string
  payload?: unknown
  instanceId?: string
}

export type EventEmitterValue = string | EventEmitterMessage

export const EventEmitterContext = createContext<{
  eventEmitter: EventEmitter<EventEmitterValue> | null
}>({
  eventEmitter: null,
})

export const useEventEmitterContextContext = () => useContextSelector(EventEmitterContext, (v) => v)

export function useEventEmitterSubscription(callback: Subscription<EventEmitterValue>) {
  const { eventEmitter } = useEventEmitterContextContext()
  useEmitterSubscription(eventEmitter, callback)
}
