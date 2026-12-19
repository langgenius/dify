import type { Emitter, EventType, Handler } from 'mitt'
import create from 'mitt'
import { useCallback, useEffect, useRef, useState } from 'react'

type _Events = Record<EventType, unknown>

type UseMittReturn<Events extends _Events> = {
  emit: Emitter<Events>['emit']
  /** Adds a listener and returns a function that removes it. */
  subscribe: <Key extends keyof Events>(type: Key, handler: Handler<Events[Key]>) => () => void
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

  const subscribe = useCallback<UseMittReturn<Events>['subscribe']>(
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

function useSubscribe<Events extends _Events, Key extends keyof Events>(
  { subscribe }: Pick<UseMittReturn<Events>, 'subscribe'>,
  type: Key,
  handler: Handler<Events[Key]>,
) {
  // Resubscribe after every render so the handler always sees the latest props and state.
  useEffect(() => subscribe(type, handler))
}

export { useMitt, useSubscribe }
