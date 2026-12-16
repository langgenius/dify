import { requestErrorMessage, sessionRequestError, sessionStreamError } from '../errors'

describe('Builder request errors', () => {
  it('reads the native response without consuming its body', async () => {
    const body = {
      code: 'conflict',
      message: 'Workflow revision changed',
      error: 'Retry after refreshing',
    }
    const response = new Response(JSON.stringify(body), { status: 409 })
    expect(await requestErrorMessage(response)).toBe(
      'HTTP 409: conflict: Workflow revision changed: Retry after refreshing',
    )
    expect(response.bodyUsed).toBe(false)
    expect(await response.json()).toEqual(body)
  })

  it.each(['', '<html>Bad gateway</html>', 'null', '{}'])(
    'keeps the HTTP status for an unusable body: %s',
    async (body) => {
      expect(await requestErrorMessage(new Response(body, { status: 502 }))).toBe('HTTP 502')
    },
  )

  it('supports structured client errors and ordinary exceptions', async () => {
    expect(await requestErrorMessage({ status: 409, data: { body: { code: 'conflict' } } })).toBe(
      'HTTP 409: conflict',
    )
    expect(await requestErrorMessage(new Error('Connection lost'))).toBe('Connection lost')
  })

  it.each([
    'builder_model_invocation_failed',
    'builder_model_availability_unknown',
    'builder_model_not_allowed',
    'builder_model_unavailable',
  ])('uses the same model code for HTTP, oRPC and stream failures: %s', async (code) => {
    const body = { status: 400, code, message: 'Provider diagnostics' }
    const response = new Response(JSON.stringify(body), { status: 400 })
    expect(await sessionRequestError(response)).toEqual({ code })
    expect(response.bodyUsed).toBe(false)
    expect(await sessionRequestError({ data: body })).toEqual({ code })
    expect(await sessionRequestError({ data: { status: 400, body } })).toEqual({ code })
    expect(sessionStreamError({ code, message: body.message })).toEqual({ code })
  })

  it('respects a non-recoverable stream failure without parsing the message', () => {
    const code = 'builder_model_invocation_failed'
    expect(sessionStreamError({ code, message: 'model_unavailable', recoverable: false })).toEqual({
      code,
      recoverable: false,
    })
  })

  it('keeps unrelated errors separate even when they carry a model reason', async () => {
    const body = { code: 'conflict', reason_code: 'model_unavailable', message: 'Draft changed' }
    expect(await sessionRequestError({ status: 409, data: { body } })).toBe(
      'HTTP 409: conflict: Draft changed',
    )
    expect(sessionStreamError(body)).toBe('Draft changed')
  })

  it.each([
    new Error('model_unavailable'),
    { code: 'unknown_error' },
    { data: null },
    new Response('Not JSON', { status: 500 }),
  ])('does not infer a recovery code from an unstructured error: %s', async (error) =>
    expect(typeof (await sessionRequestError(error))).toBe('string'),
  )
})
