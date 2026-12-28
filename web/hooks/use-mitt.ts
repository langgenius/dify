import type { Emitter, EventType, Handler } from 'mitt'
import create from 'mitt'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'

type _Events = Record<EventType, unknown>

type Subscribe<Events extends _Events> = <Key extends keyof Events>(
  type: Key,
  handler: Handler<Events[Key]>,
) => () => void

type UseMittReturn<Events extends _Events> = {
  subscribe: Subscribe<Events>
  emit: Emitter<Events>['emit']
}

function useMitt<Events extends _Events>(mitt?: Emitter<Events>): UseMittReturn<Events> {
  const [internalEmitter] = useState(() => create<Events>())
  const emitterRef = useRef(mitt ?? internalEmitter)

  useEffect(() => {
    if (!mitt || emitterRef.current === mitt) return

    emitterRef.current.off('*')
    emitterRef.current = mitt
  }, [mitt])

  const emit = useCallback<Emitter<Events>['emit']>(
    <Key extends keyof Events>(type: Key, event?: Events[Key]) => {
      emitterRef.current.emit(type, event as Events[Key])
    },
    [],
  )

  const subscribe = useCallback<Subscribe<Events>>(
    (type, handler) => {
      const emitter = mitt ?? emitterRef.current
      emitter.on(type, handler)
      return () => emitter.off(type, handler)
    },
    [mitt],
  )

  return {
    emit,
    subscribe,
  }
}

function useMittSubscription<Events extends _Events, Key extends keyof Events>(
  { subscribe }: Pick<UseMittReturn<Events>, 'subscribe'>,
  type: Key,
  handler: Handler<Events[Key]>,
) {
  const onEvent = useEffectEvent(handler)

  useEffect(() => subscribe(type, (event) => onEvent(event)), [subscribe, type])
}

export { useMitt, useMittSubscription }
