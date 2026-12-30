export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  if ('name' in error && error.name === 'AbortError') return true
  return 'cause' in error && isAbortError(error.cause)
}

// How browsers word the `TypeError` of a connection that failed before the response or during it:
// Chromium, Gecko, WebKit, then WebKit before Safari 17.
const CONNECTION_FAILURE =
  /^(?:Failed to fetch(?: \(.+\))?$|network error|NetworkError when attempting to fetch|Content-Length header of network response exceeds|Error in input stream|Load failed|The Internet connection appears to be offline|The network connection was lost|Could not connect to the server|A server with the specified hostname could not be found)/

/**
 * What stopped a request: oRPC keeps it as the `cause` of the plain `Error` for a body it could not
 * read. A subclass states its owner's own failure, whatever caused it.
 */
const getTransportError = (error: unknown): unknown =>
  error instanceof Error && error.constructor === Error && error.cause
    ? getTransportError(error.cause)
    : error

/**
 * Whether a request failed because of the connection rather than the server. Ky wraps the browser's
 * error in its own `NetworkError`; a direct `fetch` or a stream read rejects with it.
 */
export function isNetworkError(error: unknown): boolean {
  const failure = getTransportError(error)
  return (
    failure instanceof Error &&
    (failure.name === 'NetworkError' ||
      (failure instanceof TypeError && CONNECTION_FAILURE.test(failure.message)))
  )
}

/** Whether the client gave up on a request: Ky's `TimeoutError`, or an aborted deadline signal. */
export function isTimeoutError(error: unknown): boolean {
  const failure = getTransportError(error)
  return (
    (failure instanceof Error || failure instanceof DOMException) && failure.name === 'TimeoutError'
  )
}

/** Whether a request got no complete answer, so no server text explains the failure. */
export const isUnansweredRequest = (error: unknown) =>
  isNetworkError(error) || isTimeoutError(error)

export function reportClientError(error: unknown) {
  if (!isAbortError(error)) console.error(error)
}
