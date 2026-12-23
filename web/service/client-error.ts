export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  if ('name' in error && error.name === 'AbortError') return true
  return 'cause' in error && isAbortError(error.cause)
}

// How browsers word the `TypeError` of a connection that failed before the response or during it:
// Chromium, Gecko, WebKit, then WebKit before Safari 17.
const CONNECTION_FAILURE =
  /^(?:Failed to fetch(?: \(.+\))?$|network error|NetworkError when attempting to fetch|Error in input stream|Load failed|The Internet connection appears to be offline|The network connection was lost|Could not connect to the server|A server with the specified hostname could not be found)/

/**
 * Whether a request failed because of the connection rather than the server. Ky wraps the browser's
 * error in its own `NetworkError`, oRPC keeps it as the `cause` of a body it could not read, and a
 * direct `fetch` or a stream read rejects with it.
 */
export function isNetworkError(error: unknown): error is Error {
  if (!(error instanceof Error)) return false
  return (
    error.name === 'NetworkError' ||
    (error instanceof TypeError && CONNECTION_FAILURE.test(error.message)) ||
    // A subclass states its owner's own failure, whatever caused it.
    (error.constructor === Error && isNetworkError(error.cause))
  )
}

/** Whether the client gave up on a request: Ky's `TimeoutError`, or an aborted deadline signal. */
export function isTimeoutError(error: unknown): error is Error | DOMException {
  return (error instanceof Error || error instanceof DOMException) && error.name === 'TimeoutError'
}

/** Whether a request got no answer at all, so no server text explains the failure. */
export const isUnansweredRequest = (error: unknown) =>
  isNetworkError(error) || isTimeoutError(error)

export function reportClientError(error: unknown) {
  if (!isAbortError(error)) console.error(error)
}
