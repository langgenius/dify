// @vitest-environment node

import type { Mock } from 'vite-plus/test'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { resolveZendeskLocale } from '../locale'
import { createZendeskRuntime } from '../runtime'

describe('Zendesk runtime', () => {
  let api: Mock
  let runtime: ReturnType<typeof createZendeskRuntime>

  beforeEach(() => {
    api = vi.fn()
    runtime = createZendeskRuntime(() => api)
  })

  it('queues fields and opens only after the single requested load is ready', async () => {
    const fieldsCallback = vi.fn()
    runtime.setConversationFields(
      [{ id: 'email', value: 'user@example.com' }],
      'CLOUD',
      fieldsCallback,
    )

    const firstOpen = runtime.open('CLOUD')
    const secondOpen = runtime.open('CLOUD')

    expect(runtime.getSnapshot()).toEqual({ attempt: 1, status: 'loading' })
    expect(api).not.toHaveBeenCalled()

    runtime.markReady()
    await Promise.all([firstOpen, secondOpen])

    expect(api).toHaveBeenCalledWith(
      'messenger:set',
      'conversationFields',
      [{ id: 'email', value: 'user@example.com' }],
      expect.any(Function),
    )
    const flushedFieldsCallback = api.mock.calls[0]![3] as () => void
    flushedFieldsCallback()
    expect(fieldsCallback).toHaveBeenCalledOnce()
    expect(api).toHaveBeenNthCalledWith(2, 'messenger', 'show')
    expect(api).toHaveBeenNthCalledWith(3, 'messenger', 'open')
    expect(runtime.getSnapshot()).toEqual({ attempt: 1, status: 'ready' })
  })

  it('flushes only the latest pending value for each field', async () => {
    runtime.setConversationFields(
      [
        { id: 'email', value: 'old@example.com' },
        { id: 'workspace', value: 'workspace-1' },
      ],
      'CLOUD',
    )
    runtime.setConversationFields(
      [
        { id: 'email', value: 'new@example.com' },
        { id: 'plan', value: 'professional-plan' },
      ],
      'CLOUD',
    )

    const openPromise = runtime.open('CLOUD')
    runtime.markReady()
    await openPromise

    expect(api).toHaveBeenNthCalledWith(
      1,
      'messenger:set',
      'conversationFields',
      [
        { id: 'email', value: 'new@example.com' },
        { id: 'workspace', value: 'workspace-1' },
        { id: 'plan', value: 'professional-plan' },
      ],
      undefined,
    )
    expect(api).toHaveBeenCalledTimes(3)
  })

  it('can retry a failed load and report the original failure', async () => {
    const failedOpen = runtime.open('CLOUD')
    runtime.markFailed()

    await expect(failedOpen).rejects.toThrow('Failed to load Zendesk')
    expect(runtime.getSnapshot()).toEqual({ attempt: 1, status: 'error' })

    const retriedOpen = runtime.open('CLOUD')
    expect(runtime.getSnapshot()).toEqual({ attempt: 2, status: 'loading' })

    runtime.markReady()
    await retriedOpen

    expect(api).toHaveBeenCalledWith('messenger', 'show')
    expect(api).toHaveBeenCalledWith('messenger', 'open')
  })

  it('opens the widget even when applying the initial theme throws', async () => {
    const error = new Error('Customization failed')
    using warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    api.mockImplementation((_command, action) => {
      if (action === 'customization') throw error
    })

    const open = runtime.open('CLOUD')
    runtime.markReady({ theme: 'dark' })

    await expect(open).resolves.toBeUndefined()
    expect(warn).toHaveBeenCalledWith('Failed to apply the Zendesk theme', error)
    expect(api).toHaveBeenCalledWith('messenger', 'open')

    api.mockImplementation(() => {})
    runtime.syncTheme('dark')
    expect(api).toHaveBeenLastCalledWith('messenger:set', 'customization', {
      theme: expect.objectContaining({ background: '#222225' }),
    })
  })

  it('applies the initial locale before opening and deduplicates unchanged updates', async () => {
    const open = runtime.open('CLOUD')
    runtime.markReady({ locale: 'en-us' })
    await open

    expect(api).toHaveBeenNthCalledWith(1, 'messenger:set', 'locale', 'en-us')
    expect(api).toHaveBeenNthCalledWith(2, 'messenger', 'show')
    expect(api).toHaveBeenNthCalledWith(3, 'messenger', 'open')

    runtime.syncLocale('en-us')
    expect(api).toHaveBeenCalledTimes(3)

    runtime.syncLocale('zh-cn')
    expect(api).toHaveBeenNthCalledWith(4, 'messenger:set', 'locale', 'zh-cn')
  })

  it('opens the widget even when applying the initial locale throws', async () => {
    const error = new Error('Locale failed')
    using warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    api.mockImplementation((_command, action) => {
      if (action === 'locale') throw error
    })

    const open = runtime.open('CLOUD')
    runtime.markReady({ locale: 'en-us' })

    await expect(open).resolves.toBeUndefined()
    expect(warn).toHaveBeenCalledWith('Failed to apply the Zendesk locale', error)
    expect(api).toHaveBeenCalledWith('messenger', 'open')

    api.mockImplementation(() => {})
    runtime.syncLocale('en-us')
    expect(api).toHaveBeenLastCalledWith('messenger:set', 'locale', 'en-us')
  })

  it.each([
    { input: 'en-US', expected: 'en-us' },
    { input: 'zh-Hans', expected: 'zh-cn' },
    { input: 'zh-Hant', expected: 'zh-tw' },
    { input: 'ja-JP', expected: 'ja' },
    { input: 'fa-IR', expected: 'en-us' },
    { input: '', expected: 'en-us' },
    { input: undefined, expected: 'en-us' },
  ])('maps Dify locale $input to Zendesk locale $expected', ({ input, expected }) => {
    expect(resolveZendeskLocale(input)).toBe(expected)
  })

  it('does not load or queue fields outside Cloud deployments', async () => {
    runtime.setConversationFields([{ id: 'plan', value: 'sandbox-plan' }], 'COMMUNITY')
    await runtime.open('COMMUNITY')

    expect(runtime.getSnapshot()).toEqual({ attempt: 0, status: 'idle' })
    expect(api).not.toHaveBeenCalled()
  })
})
