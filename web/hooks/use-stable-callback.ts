import { useLayoutEffect, useMemo, useRef } from 'react'

/**
 * Returns a referentially stable callback wrapper while always invoking the latest function,
 * preserving `undefined` when no callback is provided.
 */
export function useStableCallback<T extends (...args: never[]) => unknown>(callback: T): T
export function useStableCallback<T extends (...args: never[]) => unknown>(
  callback: T | undefined,
): T | undefined
export function useStableCallback<T extends (...args: never[]) => unknown>(
  callback: T | undefined,
): T | undefined {
  const callbackRef = useRef(callback)

  useLayoutEffect(() => {
    callbackRef.current = callback
  }, [callback])

  const hasCallback = Boolean(callback)

  return useMemo(() => {
    if (!hasCallback) return undefined

    return ((...args: Parameters<T>) => {
      const current = callbackRef.current
      return current ? Reflect.apply(current, undefined, args) : undefined
    }) as T
  }, [hasCallback])
}
