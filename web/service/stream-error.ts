/** Codes `streamEvents` reports for failures that happen in the browser rather than on the server. */
export const CLIENT_STREAM_ERROR_CODES = {
  connection: 'connection_failed',
  invalidData: 'invalid_data',
  streamRead: 'stream_read_error',
} as const

const clientStreamErrorCodes = new Set<string>(Object.values(CLIENT_STREAM_ERROR_CODES))

/**
 * Whether a stream error carries a reason written by the server. Server errors (an HTTP error
 * body or an SSE `error` frame) always have a code; browser failures, such as a dropped network
 * connection or a thrown exception, have none or a client code, and their text is not for users.
 */
export const isServerReportedStreamError = (code?: string): code is string =>
  !!code && !clientStreamErrorCodes.has(code)
