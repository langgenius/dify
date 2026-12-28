import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { useObjectUrl } from '../use-object-url'

describe('useObjectUrl', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('returns undefined when blob is undefined and does not call URL APIs', () => {
    const createSpy = vi.spyOn(URL, 'createObjectURL')
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL')

    const { result } = renderHook(({ blob }: { blob: Blob | undefined }) => useObjectUrl(blob), {
      initialProps: { blob: undefined },
    })

    expect(result.current).toBeUndefined()
    expect(createSpy).not.toHaveBeenCalled()
    expect(revokeSpy).not.toHaveBeenCalled()
  })

  it('creates an object URL for a blob, revokes old URLs on change, and revokes on unmount', () => {
    const createSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValueOnce('blob:first')
      .mockReturnValueOnce('blob:second')
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

    const firstBlob = new Blob(['first'], { type: 'text/plain' })
    const secondBlob = new Blob(['second'], { type: 'text/plain' })

    const { result, rerender, unmount } = renderHook<
      string | undefined,
      { blob: Blob | undefined }
    >(({ blob }) => useObjectUrl(blob), { initialProps: { blob: firstBlob } })

    expect(result.current).toBe('blob:first')
    expect(createSpy).toHaveBeenCalledWith(firstBlob)

    rerender({ blob: secondBlob })
    expect(revokeSpy).toHaveBeenCalledWith('blob:first')
    expect(result.current).toBe('blob:second')
    expect(createSpy).toHaveBeenCalledWith(secondBlob)

    unmount()
    expect(revokeSpy).toHaveBeenCalledWith('blob:second')
  })

  it('revokes URL and returns undefined when blob becomes undefined', () => {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:temp')
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

    const blob = new Blob(['data'], { type: 'image/png' })
    const { result, rerender } = renderHook<string | undefined, { value: Blob | undefined }>(
      ({ value }) => useObjectUrl(value),
      { initialProps: { value: blob } },
    )

    expect(result.current).toBe('blob:temp')

    rerender({ value: undefined })
    expect(revokeSpy).toHaveBeenCalledWith('blob:temp')
    expect(result.current).toBeUndefined()
  })
})
