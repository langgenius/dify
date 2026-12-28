// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { parsePluginErrorMessage } from '../error-parser'

describe('parsePluginErrorMessage', () => {
  it('extracts the reason a plugin gave', () => {
    const error = new Error('req_id: 1 PluginInvokeError: {"message":"Bad credentials"}')

    expect(parsePluginErrorMessage(error)).toBe('Bad credentials')
  })

  it('translates a request that got no response', () => {
    expect(parsePluginErrorMessage(new TypeError('Failed to fetch'))).toBe(
      'requestErrors.generic.network',
    )
  })
})
