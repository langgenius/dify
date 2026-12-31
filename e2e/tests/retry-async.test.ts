import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { retryAsync } from '../scripts/common.ts'

describe('retryAsync', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('returns the result after a transient failure', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const wait = vi.fn(async () => {})
    const operation = vi
      .fn<() => Promise<string>>()
      .mockRejectedValueOnce(new Error('TLS handshake timeout'))
      .mockResolvedValueOnce('pulled')

    await expect(
      retryAsync(operation, { attempts: 3, delayMs: 10_000, description: 'Image pull', wait }),
    ).resolves.toBe('pulled')
    expect(operation).toHaveBeenCalledTimes(2)
    expect(wait).toHaveBeenCalledExactlyOnceWith(10_000)
    expect(console.warn).toHaveBeenCalledWith(
      expect.stringContaining('Image pull failed on attempt 1/3'),
    )
  })

  it('rethrows the last error once every attempt fails', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const wait = vi.fn(async () => {})
    const operation = vi.fn<() => Promise<string>>(async () => {
      throw new Error(`failure ${operation.mock.calls.length}`)
    })

    await expect(
      retryAsync(operation, { attempts: 3, delayMs: 5, description: 'Image pull', wait }),
    ).rejects.toThrow('failure 3')
    expect(operation).toHaveBeenCalledTimes(3)
    expect(wait).toHaveBeenCalledTimes(2)
  })

  it('does not wait when the first attempt succeeds', async () => {
    const wait = vi.fn(async () => {})

    await expect(
      retryAsync(async () => 'ok', { attempts: 3, delayMs: 5, description: 'Image pull', wait }),
    ).resolves.toBe('ok')
    expect(wait).not.toHaveBeenCalled()
  })
})
