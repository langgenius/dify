import type { AutoAvatarGenerator } from '../runtime'
import type { AutoAvatarResult } from '../spec'
import type { IconPickerInputValue } from '@/app/components/base/icon-picker'
import { act, renderHook } from '@testing-library/react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { CELL_GRID_COUNT } from '../spec'
import { useAutoAvatar } from '../use-auto-avatar'

const mocks = vi.hoisted(() => ({
  disableUploadImageAsIcon: false,
  getAutoAvatarGenerator: vi.fn<() => Promise<AutoAvatarGenerator | null>>(),
  renderAutoAvatarDataUrl: vi.fn<(avatar: AutoAvatarResult) => string | null>(),
  renderAutoAvatarPngFile:
    vi.fn<(avatar: AutoAvatarResult, fileName?: string) => Promise<File | null>>(),
  uploadFile: vi.fn(),
}))

vi.mock('@/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config')>()
  return {
    ...actual,
    get DISABLE_UPLOAD_IMAGE_AS_ICON() {
      return mocks.disableUploadImageAsIcon
    },
  }
})

vi.mock('../runtime', () => ({
  getAutoAvatarGenerator: (...args: unknown[]) => mocks.getAutoAvatarGenerator(...(args as [])),
}))

vi.mock('../render', () => ({
  renderAutoAvatarDataUrl: (avatar: AutoAvatarResult) => mocks.renderAutoAvatarDataUrl(avatar),
  renderAutoAvatarPngFile: (avatar: AutoAvatarResult, fileName?: string) =>
    mocks.renderAutoAvatarPngFile(avatar, fileName),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'files.upload.post': mocks.uploadFile,
    }),
  }
})

const defaultEmoji = {
  type: 'emoji',
  icon: '🧸',
  background: '#F5F3FF',
} as const satisfies IconPickerInputValue

function makeAvatar(name: string, variant = 0, desc = ''): AutoAvatarResult {
  return {
    name,
    variant,
    key: `${name}#${variant}:${desc}`,
    attrs: { eyes: 'dots', top: 'twin', mode: 'solid', body_w: '12' },
    text: {},
    grid: new Uint8Array(CELL_GRID_COUNT),
    bg: '#F4F1EA',
    ink: '#0033FF',
    accent: '#33B9FA',
    layer: '#9DD8F1',
    engine: 'library',
  }
}

function renderAutoAvatarHook(initialProps: Partial<Parameters<typeof useAutoAvatar>[0]> = {}) {
  const { wrapper } = createConsoleQueryWrapper()
  return renderHook(
    (props: Partial<Parameters<typeof useAutoAvatar>[0]>) =>
      useAutoAvatar({
        defaultAuto: true,
        initialIcon: defaultEmoji,
        name: '',
        ...props,
      }),
    { initialProps, wrapper },
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.disableUploadImageAsIcon = false
  mocks.getAutoAvatarGenerator.mockReset().mockResolvedValue(null)
  mocks.renderAutoAvatarDataUrl
    .mockReset()
    .mockImplementation((avatar) => `data:image/png;base64,${avatar.key}`)
  mocks.renderAutoAvatarPngFile
    .mockReset()
    .mockImplementation(
      async (avatar, fileName = 'agent-avatar.png') =>
        new File([avatar.key], fileName, { type: 'image/png' }),
    )
  mocks.uploadFile.mockReset().mockResolvedValue({
    id: 'uploaded-file-1',
    name: 'agent-avatar.png',
    size: 16,
  })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useAutoAvatar hook contract', () => {
  it('debounces typing by 250ms, forwards role+description into desc, and cancels stale async generations', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const firstGen = createDeferred<AutoAvatarResult>()
    const secondGen = createDeferred<AutoAvatarResult>()
    const generate = vi
      .fn<AutoAvatarGenerator['generate']>()
      .mockReturnValueOnce(firstGen.promise)
      .mockReturnValueOnce(secondGen.promise)
    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'model',
      reason: '',
      generate,
    })

    const { result, rerender } = renderAutoAvatarHook({
      name: '',
      role: '',
      description: '',
    })

    rerender({ name: 'Code Reviewer', role: 'Security', description: 'Audits PRs' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200)
    })
    expect(generate).not.toHaveBeenCalled()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(50)
    })
    expect(generate).toHaveBeenCalledExactlyOnceWith('Code Reviewer', {
      desc: 'Security Audits PRs',
      variant: 0,
    })
    expect(result.current.isGenerating).toBe(true)

    // Typing a new name starts a newer generation before the first settles.
    rerender({ name: 'Travel Planner', role: 'Concierge', description: 'Books flights' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(generate).toHaveBeenCalledTimes(2)
    expect(generate).toHaveBeenLastCalledWith('Travel Planner', {
      desc: 'Concierge Books flights',
      variant: 0,
    })

    // Resolving the stale first generation must NOT overwrite the pending second one.
    await act(async () => {
      firstGen.resolve(makeAvatar('Code Reviewer', 0, 'Security Audits PRs'))
      await Promise.resolve()
    })
    expect(result.current.displayIcon).toEqual(defaultEmoji)
    expect(result.current.isGenerating).toBe(true)

    await act(async () => {
      secondGen.resolve(makeAvatar('Travel Planner', 0, 'Concierge Books flights'))
      await Promise.resolve()
    })
    expect(result.current.isGenerating).toBe(false)
    expect(result.current.isAutoActive).toBe(true)
    expect(result.current.displayIcon).toEqual({
      type: 'link',
      url: 'data:image/png;base64,Travel Planner#0:Concierge Books flights',
    })
  })

  it('does not trigger a spurious variant-0 run after shuffle-then-edit and resets to variant 0 after debounce', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const generate = vi.fn<AutoAvatarGenerator['generate']>(async (name, options) =>
      makeAvatar(name, options?.variant ?? 0, options?.desc ?? ''),
    )
    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'model',
      reason: '',
      generate,
    })

    const { result, rerender } = renderAutoAvatarHook({ name: 'Reviewer' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(generate).toHaveBeenCalledTimes(1)
    expect(generate).toHaveBeenLastCalledWith('Reviewer', { desc: '', variant: 0 })

    // Shuffle immediately runs variant 1 for 'Reviewer'.
    await act(async () => {
      result.current.regenerate()
      await Promise.resolve()
    })
    expect(generate).toHaveBeenCalledTimes(2)
    expect(generate).toHaveBeenLastCalledWith('Reviewer', { desc: '', variant: 1 })
    expect(result.current.displayIcon).toEqual({
      type: 'link',
      url: 'data:image/png;base64,Reviewer#1:',
    })

    // Editing text before debounce settles must NOT fire a wasted variant-0 run for 'Reviewer'.
    rerender({ name: 'Reviewer Pro' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(150)
    })
    expect(generate).toHaveBeenCalledTimes(2)

    // Once debounce settles, canonical variant 0 runs once for the new text.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100)
    })
    expect(generate).toHaveBeenCalledTimes(3)
    expect(generate).toHaveBeenLastCalledWith('Reviewer Pro', { desc: '', variant: 0 })
    expect(result.current.displayIcon).toEqual({
      type: 'link',
      url: 'data:image/png;base64,Reviewer Pro#0:',
    })
  })

  it('clears preview and generating state immediately when text empties without flashing stale preview on next edit', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const nextGen = createDeferred<AutoAvatarResult>()
    const generate = vi
      .fn<AutoAvatarGenerator['generate']>()
      .mockResolvedValueOnce(makeAvatar('First Agent', 0, ''))
      .mockReturnValueOnce(nextGen.promise)
    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'model',
      reason: '',
      generate,
    })

    const { result, rerender } = renderAutoAvatarHook({ name: 'First Agent' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(result.current.displayIcon).toEqual({
      type: 'link',
      url: 'data:image/png;base64,First Agent#0:',
    })

    // Clearing the text must immediately restore the fallback icon and stop generating.
    rerender({ name: '' })
    expect(result.current.displayIcon).toEqual(defaultEmoji)
    expect(result.current.isGenerating).toBe(false)
    expect(result.current.isAutoActive).toBe(false)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(300)
    })

    // Typing a new name must not flash the old 'First Agent' preview before debounce OR while generating.
    rerender({ name: 'Second Agent' })
    expect(result.current.displayIcon).toEqual(defaultEmoji)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(result.current.isGenerating).toBe(true)
    expect(result.current.displayIcon).toEqual(defaultEmoji)

    await act(async () => {
      nextGen.resolve(makeAvatar('Second Agent', 0, ''))
      await Promise.resolve()
    })
    expect(result.current.isGenerating).toBe(false)
    expect(result.current.displayIcon).toEqual({
      type: 'link',
      url: 'data:image/png;base64,Second Agent#0:',
    })
  })

  it('keeps manual icon locked across debounced text edits', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const generate = vi.fn<AutoAvatarGenerator['generate']>(async (name, options) =>
      makeAvatar(name, options?.variant ?? 0, options?.desc ?? ''),
    )
    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'model',
      reason: '',
      generate,
    })

    const { result, rerender } = renderAutoAvatarHook({ name: 'Alpha' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(generate).toHaveBeenCalledTimes(1)

    act(() => {
      result.current.selectManualIcon({ type: 'emoji', icon: '🤖', background: '#F3FEE7' })
    })
    expect(result.current.mode).toBe('manual')
    expect(result.current.hasManualSelection).toBe(true)

    rerender({ name: 'Beta', description: 'New desc' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300)
    })
    expect(generate).toHaveBeenCalledTimes(1)
    expect(result.current.displayIcon).toEqual({ type: 'emoji', icon: '🤖', background: '#F3FEE7' })

    const resolved = await result.current.resolveForSubmit({
      name: 'Beta',
      description: 'New desc',
    })
    expect(resolved).toEqual({ icon_type: 'emoji', icon: '🤖', icon_background: '#F3FEE7' })
    expect(mocks.uploadFile).not.toHaveBeenCalled()
  })

  it('deduplicates concurrent resolveForSubmit uploads, caches unchanged retries, and re-uploads after shuffle or edit', async () => {
    const generate = vi.fn<AutoAvatarGenerator['generate']>(async (name, options) =>
      makeAvatar(name, options?.variant ?? 0, options?.desc ?? ''),
    )
    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'model',
      reason: '',
      generate,
    })

    const firstUpload = createDeferred<{ id: string; name: string; size: number }>()
    mocks.uploadFile
      .mockReturnValueOnce(firstUpload.promise)
      .mockResolvedValueOnce({ id: 'uploaded-file-2', name: 'agent-avatar.png', size: 16 })
      .mockResolvedValueOnce({ id: 'uploaded-file-3', name: 'agent-avatar.png', size: 16 })

    const { result, rerender } = renderAutoAvatarHook({ name: 'Cache Agent', debounceMs: 0 })
    await act(async () => {
      await Promise.resolve()
    })

    // Two concurrent submit calls for the same key share one upload request.
    let p1!: Promise<unknown>
    let p2!: Promise<unknown>
    act(() => {
      p1 = result.current.resolveForSubmit({ name: 'Cache Agent' })
      p2 = result.current.resolveForSubmit({ name: 'Cache Agent' })
    })
    expect(result.current.isUploading).toBe(true)

    let r1: unknown
    let r2: unknown
    await act(async () => {
      firstUpload.resolve({ id: 'uploaded-file-1', name: 'agent-avatar.png', size: 16 })
      ;[r1, r2] = await Promise.all([p1, p2])
    })
    expect(r1).toEqual({ icon_type: 'image', icon: 'uploaded-file-1', icon_background: undefined })
    expect(r2).toEqual(r1)
    expect(mocks.uploadFile).toHaveBeenCalledTimes(1)

    // Retrying unchanged text reuses uploadedCacheRef without uploading again.
    let r3: unknown
    await act(async () => {
      r3 = await result.current.resolveForSubmit({ name: 'Cache Agent' })
    })
    expect(r3).toEqual(r1)
    expect(mocks.uploadFile).toHaveBeenCalledTimes(1)

    // Shuffling invalidates the cache key and uploads a fresh PNG.
    await act(async () => {
      result.current.regenerate()
      await Promise.resolve()
    })
    let rShuffled: unknown
    await act(async () => {
      rShuffled = await result.current.resolveForSubmit({ name: 'Cache Agent' })
    })
    expect(rShuffled).toEqual({
      icon_type: 'image',
      icon: 'uploaded-file-2',
      icon_background: undefined,
    })
    expect(mocks.uploadFile).toHaveBeenCalledTimes(2)

    // Editing text invalidates the cache key and uploads a fresh PNG.
    rerender({ name: 'Renamed Agent', debounceMs: 0 })
    await act(async () => {
      await Promise.resolve()
    })
    let rRenamed: unknown
    await act(async () => {
      rRenamed = await result.current.resolveForSubmit({ name: 'Renamed Agent' })
    })
    expect(rRenamed).toEqual({
      icon_type: 'image',
      icon: 'uploaded-file-3',
      icon_background: undefined,
    })
    expect(mocks.uploadFile).toHaveBeenCalledTimes(3)
  })

  it('rethrows upload failures for the caller to handle and recovers on retry', async () => {
    const generate = vi.fn<AutoAvatarGenerator['generate']>(async (name, options) =>
      makeAvatar(name, options?.variant ?? 0, options?.desc ?? ''),
    )
    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'model',
      reason: '',
      generate,
    })
    mocks.uploadFile
      .mockRejectedValueOnce(new Error('Upload quota exceeded'))
      .mockResolvedValueOnce({ id: 'recovered-id', name: 'agent-avatar.png', size: 16 })

    const { result } = renderAutoAvatarHook({ name: 'Retry Agent', debounceMs: 0 })
    await act(async () => {
      await Promise.resolve()
    })

    await act(async () => {
      await expect(result.current.resolveForSubmit({ name: 'Retry Agent' })).rejects.toThrow(
        'Upload quota exceeded',
      )
    })
    expect(result.current.isUploading).toBe(false)

    let recovered: unknown
    await act(async () => {
      recovered = await result.current.resolveForSubmit({ name: 'Retry Agent' })
    })
    expect(recovered).toEqual({
      icon_type: 'image',
      icon: 'recovered-id',
      icon_background: undefined,
    })
    expect(mocks.uploadFile).toHaveBeenCalledTimes(2)
  })

  it('falls back silently to the manual payload when the generator or PNG export is unavailable', async () => {
    mocks.getAutoAvatarGenerator.mockResolvedValue(null)
    const { result } = renderAutoAvatarHook({ name: 'Offline Agent', debounceMs: 0 })
    await act(async () => {
      await Promise.resolve()
    })
    let offlinePayload: unknown
    await act(async () => {
      offlinePayload = await result.current.resolveForSubmit({ name: 'Offline Agent' })
    })
    expect(offlinePayload).toEqual({
      icon_type: 'emoji',
      icon: '🧸',
      icon_background: '#F5F3FF',
    })

    mocks.getAutoAvatarGenerator.mockResolvedValue({
      engine: 'library',
      reason: '',
      generate: async (name) => makeAvatar(name),
    })
    mocks.renderAutoAvatarPngFile.mockResolvedValueOnce(null)
    let noCanvasPayload: unknown
    await act(async () => {
      noCanvasPayload = await result.current.resolveForSubmit({ name: 'No Canvas Agent' })
    })
    expect(noCanvasPayload).toEqual({
      icon_type: 'emoji',
      icon: '🧸',
      icon_background: '#F5F3FF',
    })
    expect(mocks.uploadFile).not.toHaveBeenCalled()
  })

  it('disables auto-generation completely when DISABLE_UPLOAD_IMAGE_AS_ICON is true', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    mocks.disableUploadImageAsIcon = true

    const { result, rerender } = renderAutoAvatarHook({ name: '' })
    expect(result.current.canAutoGenerate).toBe(false)
    expect(result.current.mode).toBe('manual')
    expect(result.current.isAutoActive).toBe(false)

    rerender({ name: 'Blocked Agent' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300)
    })
    act(() => {
      result.current.regenerate()
    })
    expect(mocks.getAutoAvatarGenerator).not.toHaveBeenCalled()
    expect(result.current.displayIcon).toEqual(defaultEmoji)
    expect(await result.current.resolveForSubmit({ name: 'Blocked Agent' })).toEqual({
      icon_type: 'emoji',
      icon: '🧸',
      icon_background: '#F5F3FF',
    })
    expect(mocks.uploadFile).not.toHaveBeenCalled()
  })
})
