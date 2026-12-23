import * as reactI18next from 'react-i18next'
import { describe, expect, it, vi } from 'vite-plus/test'
import { consoleClient } from '@/service/console'
import { getErrorMessage } from '../error-message'

describe('getErrorMessage', () => {
  it("returns the error's own text", () => {
    expect(getErrorMessage(new Error('Name already exists'))).toBe('Name already exists')
    expect(getErrorMessage('Name already exists')).toBeUndefined()
  })

  it('translates a request that got no response instead of showing its transport text', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    const unreachable = await consoleClient.account.profile.get().catch((error: unknown) => error)

    expect(unreachable).toMatchObject({ name: 'NetworkError' })
    expect(getErrorMessage(unreachable)).toBe('requestErrors.generic.network')
    expect(getErrorMessage(new DOMException('Signal timed out.', 'TimeoutError'))).toBe(
      'requestErrors.generic.timeout',
    )
  })

  it('still says something while the translations are not loaded', () => {
    const i18n = reactI18next.getI18n()
    const getI18n = vi
      .spyOn(reactI18next, 'getI18n')
      .mockReturnValue({ ...i18n, getResourceBundle: () => undefined })

    expect(getErrorMessage(new TypeError('Failed to fetch'))).toBe('api.actionFailed')
    getI18n.mockRestore()
  })
})
