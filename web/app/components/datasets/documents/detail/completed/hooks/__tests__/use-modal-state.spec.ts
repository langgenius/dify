import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import * as modalStateHooks from '../use-modal-state'

const childChunk: ChildChunkResponse = {
  id: 'child-1',
  segment_id: 'segment-1',
  position: 1,
  content: 'Child chunk content',
  word_count: 19,
  created_at: 1700000000,
  updated_at: 1700000000,
  type: 'automatic',
}

const segment: SegmentResponse = {
  id: 'segment-1',
  document_id: 'document-1',
  position: 1,
  content: 'Chunk content',
  sign_content: '',
  word_count: 13,
  tokens: 3,
  keywords: [],
  index_node_id: 'index-1',
  index_node_hash: 'hash-1',
  hit_count: 0,
  enabled: true,
  disabled_at: 0,
  disabled_by: '',
  status: 'completed',
  created_by: 'user-1',
  created_at: 1700000000,
  indexing_at: 1700000000,
  completed_at: 1700000000,
  error: null,
  stopped_at: 0,
  answer: null,
  summary: null,
  updated_by: null,
  updated_at: 1700000000,
  attachments: [],
  child_chunks: [childChunk],
}

const renderDatasetModalState = modalStateHooks.useModalState

describe('useModalState', () => {
  const onNewSegmentModalChange = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
  })

  const renderModalState = () =>
    renderHook(() => renderDatasetModalState({ onNewSegmentModalChange }))

  it('should close child detail when opening segment detail', () => {
    const { result } = renderModalState()
    const childDetail = childChunk
    const segmentDetail = segment

    act(() => {
      result.current.onClickSlice(childDetail)
    })
    act(() => {
      result.current.onClickCard(segmentDetail)
    })

    expect(result.current.currSegment.showModal).toBe(true)
    expect(result.current.currSegment.segInfo).toEqual(segmentDetail)
    expect(result.current.currChildChunk.showModal).toBe(false)
  })

  it('keeps the segment session until its exit completes, then clears it', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickCard(segment, true)
    })
    act(() => {
      result.current.onCloseSegmentDetail()
    })

    expect(result.current.currSegment).toEqual({
      segInfo: segment,
      showModal: false,
      isEditMode: true,
    })

    act(() => {
      result.current.onSegmentDetailOpenChangeComplete(false)
    })

    expect(result.current.currSegment).toEqual({ showModal: false })
  })

  it('keeps child chunk open when the segment drawer finishes closing into a child chunk', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickCard(segment)
    })
    act(() => {
      result.current.onClickSlice(childChunk)
    })
    act(() => {
      result.current.onSegmentDetailOpenChangeComplete(false)
    })

    expect(result.current.currSegment).toEqual({ showModal: false })
    expect(result.current.currChildChunk.showModal).toBe(true)
  })

  it('clears the child chunk session once its drawer finishes closing', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickSlice(childChunk)
    })
    act(() => {
      result.current.onCloseChildSegmentDetail()
    })

    expect(result.current.currChildChunk).toEqual({ childChunkInfo: childChunk, showModal: false })

    act(() => {
      result.current.onChildSegmentDetailOpenChangeComplete(false)
    })

    expect(result.current.currChildChunk).toEqual({ showModal: false })
  })

  it('ignores an open completion from segment and child detail handlers', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickCard(segment, true)
    })
    act(() => {
      result.current.onCloseSegmentDetail()
    })
    act(() => {
      result.current.onSegmentDetailOpenChangeComplete(true)
    })
    expect(result.current.currSegment.segInfo).toEqual(segment)

    act(() => {
      result.current.onClickSlice(childChunk)
    })
    act(() => {
      result.current.onCloseChildSegmentDetail()
    })
    act(() => {
      result.current.onChildSegmentDetailOpenChangeComplete(true)
    })
    expect(result.current.currChildChunk.childChunkInfo).toEqual(childChunk)
  })

  it('does not replace closed sibling state references when opening a drawer', () => {
    const { result } = renderModalState()
    const initialChildChunk = result.current.currChildChunk

    act(() => {
      result.current.onClickCard(segment)
    })
    expect(result.current.currChildChunk).toBe(initialChildChunk)

    const { result: secondResult } = renderModalState()
    const initialSegment = secondResult.current.currSegment

    act(() => {
      secondResult.current.onClickSlice(childChunk)
    })
    expect(secondResult.current.currSegment).toBe(initialSegment)
  })

  it('does not close a newly opened segment when an earlier save finishes', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickCard(segment)
      result.current.onClickCard({ ...segment, id: 'segment-2' })
      result.current.onCloseSegmentDetailIfCurrent(segment.id)
    })

    expect(result.current.currSegment.showModal).toBe(true)
    expect(result.current.currSegment.segInfo?.id).toBe('segment-2')
  })

  it('closes the current segment when its save finishes', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickCard(segment)
      result.current.onCloseSegmentDetailIfCurrent(segment.id)
    })

    expect(result.current.currSegment.showModal).toBe(false)
  })

  it('closes the segment when the UI callback supplies a click event', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onClickCard(segment)
      Reflect.apply(result.current.onCloseSegmentDetail, undefined, [{ type: 'click' }])
    })

    expect(result.current.currSegment.showModal).toBe(false)
  })

  it('should close segment detail when opening child detail', () => {
    const { result } = renderModalState()
    const segmentDetail = segment
    const childDetail = childChunk

    act(() => {
      result.current.onClickCard(segmentDetail)
    })
    act(() => {
      result.current.onClickSlice(childDetail)
    })

    expect(result.current.currSegment.showModal).toBe(false)
    expect(result.current.currChildChunk.showModal).toBe(true)
    expect(result.current.currChildChunk.childChunkInfo).toEqual(childDetail)
  })

  it('should handle new child chunk modal', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.handleAddNewChildChunk('parent-chunk-1')
    })

    expect(result.current.showNewChildSegmentModal).toBe(true)
    expect(result.current.currChunkId).toBe('parent-chunk-1')

    act(() => {
      result.current.onCloseNewChildChunkModal()
    })

    expect(result.current.showNewChildSegmentModal).toBe(false)
  })

  it('should close new segment modal and notify parent', () => {
    const { result } = renderModalState()

    act(() => {
      result.current.onCloseNewSegmentModal()
    })

    expect(onNewSegmentModalChange).toHaveBeenCalledWith(false)
  })
})
