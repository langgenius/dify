import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { noop } from 'es-toolkit/function'
import { createContext, use } from 'react'

export type CurrSegmentType = {
  segInfo?: SegmentResponse
  showModal: boolean
  isEditMode?: boolean
}

export type CurrChildChunkType = {
  childChunkInfo?: ChildChunkResponse
  showModal: boolean
}

export type SegmentListFullScreenContextValue = {
  fullScreen: boolean
  toggleFullScreen: () => void
}

export type SegmentListSelectionContextValue = {
  currSegment: CurrSegmentType
  currChildChunk: CurrChildChunkType
}

export const SegmentListCollapsedContext = createContext<boolean>(true)

export const SegmentListFullScreenContext = createContext<SegmentListFullScreenContextValue>({
  fullScreen: false,
  toggleFullScreen: noop,
})

export const SegmentListSelectionContext = createContext<SegmentListSelectionContextValue>({
  currSegment: { showModal: false },
  currChildChunk: { showModal: false },
})

export const useSegmentListCollapsed = (): boolean => use(SegmentListCollapsedContext)

export const useSegmentListFullScreen = (): SegmentListFullScreenContextValue =>
  use(SegmentListFullScreenContext)

export const useSegmentListSelection = (): SegmentListSelectionContextValue =>
  use(SegmentListSelectionContext)
