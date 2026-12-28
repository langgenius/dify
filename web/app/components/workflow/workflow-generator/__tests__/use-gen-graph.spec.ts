import type { WorkflowGenerateResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import { act, renderHook } from '@testing-library/react'
import { generatedWorkflowHistoryStorage } from '../storage'
import useGenGraph from '../use-gen-graph'

const STORAGE_KEY = 'workflow-gen-workflow-test-history'
const originalSetItem = sessionStorage.setItem

const restoreSessionStorage = () => {
  Object.defineProperty(sessionStorage, 'setItem', {
    value: originalSetItem,
    configurable: true,
    writable: true,
  })
}

const makeVersion = (marker: string): WorkflowGenerateResponse => ({
  graph: {
    nodes: [
      {
        id: marker,
        type: 'custom',
        position: { x: 0, y: 0 },
        data: { type: 'start', title: marker },
      },
    ],
    edges: [],
    viewport: { x: 0, y: 0, zoom: 0.7 },
  },
  message: marker,
})

describe('useGenGraph', () => {
  beforeEach(() => {
    generatedWorkflowHistoryStorage('workflow-test').reset()
  })

  afterEach(() => {
    restoreSessionStorage()
    vi.restoreAllMocks()
    generatedWorkflowHistoryStorage('workflow-test').reset()
  })

  describe('addVersion', () => {
    it('writes versions and index atomically under one key and caps at 10 versions', () => {
      const setItemSpy = vi.spyOn(sessionStorage, 'setItem')
      const { result } = renderHook(() => useGenGraph({ storageKey: 'workflow-test' }))

      act(() => {
        result.current.addVersion(makeVersion('v0'))
      })
      expect(setItemSpy).toHaveBeenCalledTimes(1)
      expect(setItemSpy).toHaveBeenCalledWith(
        STORAGE_KEY,
        JSON.stringify({ versions: [makeVersion('v0')], index: 0 }),
      )

      for (let i = 1; i < 12; i++) {
        act(() => {
          result.current.addVersion(makeVersion(`v${i}`))
        })
      }

      expect(result.current.versions).toHaveLength(10)
      expect(result.current.versions[0]?.message).toBe('v2')
      expect(result.current.currentVersionIndex).toBe(9)
      expect(result.current.current?.message).toBe('v11')
    })

    it('selects the last version when multiple versions are added in the same batch', () => {
      const { result } = renderHook(() => useGenGraph({ storageKey: 'workflow-test' }))

      act(() => {
        result.current.addVersion(makeVersion('first'))
        result.current.addVersion(makeVersion('second'))
      })

      expect(result.current.versions).toHaveLength(2)
      expect(result.current.currentVersionIndex).toBe(1)
      expect(result.current.current?.message).toBe('second')
    })

    it('keeps working in memory when sessionStorage rejects writes', () => {
      vi.spyOn(sessionStorage, 'setItem').mockImplementation(() => {
        throw new Error('Quota exceeded')
      })
      const { result } = renderHook(() => useGenGraph({ storageKey: 'workflow-test' }))

      act(() => {
        result.current.addVersion(makeVersion('first'))
        result.current.addVersion(makeVersion('second'))
      })

      expect(result.current.versions).toHaveLength(2)
      expect(result.current.current?.message).toBe('second')
    })
  })

  describe('validation and clamping', () => {
    it('clamps an out-of-bounds persisted index to the last version', () => {
      sessionStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ versions: [makeVersion('only')], index: 5 }),
      )

      const { result } = renderHook(() => useGenGraph({ storageKey: 'workflow-test' }))

      expect(result.current.currentVersionIndex).toBe(0)
      expect(result.current.current?.message).toBe('only')
    })

    it.each([
      'not-json',
      JSON.stringify([]),
      JSON.stringify({ versions: 'invalid', index: 0 }),
      JSON.stringify({ versions: [{ message: 'missing-graph' }], index: 0 }),
      JSON.stringify({ versions: [makeVersion('ok')], index: '0' }),
      JSON.stringify({ versions: [makeVersion('ok')], index: -1 }),
      JSON.stringify({ versions: [makeVersion('ok')], index: 1.5 }),
    ])('falls back to empty history for invalid stored payload: %s', (payload) => {
      sessionStorage.setItem(STORAGE_KEY, payload)

      const { result } = renderHook(() => useGenGraph({ storageKey: 'workflow-test' }))

      expect(result.current.versions).toEqual([])
      expect(result.current.currentVersionIndex).toBe(0)
      expect(result.current.current).toBeUndefined()
    })
  })
})
