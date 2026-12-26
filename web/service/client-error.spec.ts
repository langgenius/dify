// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { isNetworkError, isTimeoutError } from './client-error'

describe('isNetworkError', () => {
  it.each([
    'Failed to fetch',
    'Failed to fetch (cloud.dify.ai)',
    'network error',
    'NetworkError when attempting to fetch resource.',
    'Content-Length header of network response exceeds response Body.',
    'Error in input stream',
    'Load failed',
    'The Internet connection appears to be offline.',
    'The network connection was lost.',
    'Could not connect to the server.',
    'A server with the specified hostname could not be found.',
  ])('recognizes the browser error "%s"', (message) => {
    expect(isNetworkError(new TypeError(message))).toBe(true)
  })

  it('recognizes the errors that Ky and oRPC wrap around it', () => {
    const cause = new TypeError('network error')

    expect(isNetworkError(Object.assign(new Error('GET /apps'), { name: 'NetworkError' }))).toBe(
      true,
    )
    expect(isNetworkError(new Error('Cannot parse response body', { cause }))).toBe(true)
  })

  it("leaves an owner's own failure to its owner, whatever caused it", () => {
    class DraftSaveError extends Error {}

    expect(
      isNetworkError(new DraftSaveError('', { cause: new TypeError('Failed to fetch') })),
    ).toBe(false)
  })

  it.each([
    new TypeError("Cannot read properties of undefined (reading 'id')"),
    new Error('Failed to fetch app detail'),
    new TypeError('Failed to fetch dynamically imported module: https://cloud.dify.ai/a.js'),
    new DOMException('Signal timed out.', 'TimeoutError'),
    'Failed to fetch',
    undefined,
  ])('does not blame the connection for %s', (error) => {
    expect(isNetworkError(error)).toBe(false)
  })
})

describe('isTimeoutError', () => {
  it('recognizes an aborted deadline and the timeout Ky throws', () => {
    expect(isTimeoutError(new DOMException('Signal timed out.', 'TimeoutError'))).toBe(true)
    expect(isTimeoutError(Object.assign(new Error('GET /apps'), { name: 'TimeoutError' }))).toBe(
      true,
    )
    expect(isTimeoutError(new DOMException('Aborted', 'AbortError'))).toBe(false)
  })

  it('recognizes a deadline that passed while oRPC read the body', () => {
    const cause = new DOMException('Signal timed out.', 'TimeoutError')

    expect(isTimeoutError(new Error('Cannot parse response body', { cause }))).toBe(true)
  })
})
