'use client'

import { useEffect, useEffectEvent } from 'react'
import { createContext, useContextSelector } from 'use-context-selector'

type Subscription<T> = (val: T) => void

function useEmitterSubscription<T>(subscriptions: Set<Subscription<T>>, callback: Subscription<T>) {
  const onEvent = useEffectEvent(callback)
  useEffect(() => {
    const subscription: Subscription<T> = (val) => {
      onEvent(val)
    }
    subscriptions.add(subscription)
    return () => {
      subscriptions.delete(subscription)
    }
  }, [subscriptions])
}

export class EventEmitter<T> {
  private subscriptions = new Set<Subscription<T>>()

  emit = (val: T) => {
    for (const subscription of this.subscriptions) {
      subscription(val)
    }
  }

  useSubscription: (callback: Subscription<T>) => void

  constructor() {
    const subscriptions = this.subscriptions
    const useSubscription = (callback: Subscription<T>) => {
      useEmitterSubscription(subscriptions, callback)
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
