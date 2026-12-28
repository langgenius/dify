// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { CLIENT_STREAM_ERROR_CODES, isServerReportedStreamError } from '@/service/stream-error'

describe('isServerReportedStreamError', () => {
  it('accepts codes written by the server', () => {
    expect(isServerReportedStreamError('invalid_param')).toBe(true)
    expect(isServerReportedStreamError('completion_request_error')).toBe(true)
  })

  it('rejects browser failures', () => {
    expect(isServerReportedStreamError(undefined)).toBe(false)
    expect(isServerReportedStreamError('')).toBe(false)
    expect(isServerReportedStreamError(CLIENT_STREAM_ERROR_CODES.streamRead)).toBe(false)
    expect(isServerReportedStreamError(CLIENT_STREAM_ERROR_CODES.invalidData)).toBe(false)
  })
})
