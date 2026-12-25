import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { createContext, use } from 'react'

type CurrSegmentType = {
  segInfo?: SegmentResponse
  showModal: boolean
  isEditMode?: boolean
}

type CurrChildChunkType = {
  childChunkInfo?: ChildChunkResponse
  showModal: boolean
}

export type SegmentListSelectionContextValue = {
  currSegment: CurrSegmentType
  currChildChunk: CurrChildChunkType
}

export const SegmentListCollapsedContext = createContext<boolean>(true)

export const SegmentListSelectionContext = createContext<SegmentListSelectionContextValue>({
  currSegment: { showModal: false },
  currChildChunk: { showModal: false },
})

export const useSegmentListCollapsed = (): boolean => use(SegmentListCollapsedContext)

export const useSegmentListSelection = (): SegmentListSelectionContextValue =>
  use(SegmentListSelectionContext)
