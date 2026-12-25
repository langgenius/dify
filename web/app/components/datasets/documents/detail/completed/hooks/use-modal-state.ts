import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { useCallback, useState } from 'react'

type CurrSegmentType = {
  segInfo?: SegmentResponse
  showModal: boolean
  isEditMode?: boolean
}

type CurrChildChunkType = {
  childChunkInfo?: ChildChunkResponse
  showModal: boolean
}

type UseModalStateReturn = {
  currSegment: CurrSegmentType
  onClickCard: (detail: SegmentResponse, isEditMode?: boolean) => void
  onCloseSegmentDetail: () => void
  onSegmentDetailOpenChangeComplete: (open: boolean) => void
  currChildChunk: CurrChildChunkType
  currChunkId: string
  onClickSlice: (detail: ChildChunkResponse) => void
  onCloseChildSegmentDetail: () => void
  onChildSegmentDetailOpenChangeComplete: (open: boolean) => void
  onCloseNewSegmentModal: () => void
  showNewChildSegmentModal: boolean
  handleAddNewChildChunk: (parentChunkId: string) => void
  onCloseNewChildChunkModal: () => void
  isCollapsed: boolean
  toggleCollapsed: () => void
}

type UseModalStateOptions = {
  onNewSegmentModalChange: (state: boolean) => void
}

export const useModalState = (options: UseModalStateOptions): UseModalStateReturn => {
  const { onNewSegmentModalChange } = options

  const [currSegment, setCurrSegment] = useState<CurrSegmentType>({ showModal: false })
  const [currChildChunk, setCurrChildChunk] = useState<CurrChildChunkType>({ showModal: false })
  const [currChunkId, setCurrChunkId] = useState('')
  const [showNewChildSegmentModal, setShowNewChildSegmentModal] = useState(false)
  const [isCollapsed, setIsCollapsed] = useState(true)

  const onClickCard = useCallback((detail: SegmentResponse, isEditMode = false) => {
    setCurrChildChunk((prev) => (prev.showModal ? { ...prev, showModal: false } : prev))
    setCurrSegment({ segInfo: detail, showModal: true, isEditMode })
  }, [])

  const onCloseSegmentDetail = useCallback(() => {
    setCurrSegment((prev) => ({ ...prev, showModal: false }))
  }, [])

  const onSegmentDetailOpenChangeComplete = useCallback((open: boolean) => {
    if (open) return
    setCurrSegment((prev) => (prev.showModal ? prev : { showModal: false }))
  }, [])

  const onClickSlice = useCallback((detail: ChildChunkResponse) => {
    setCurrSegment((prev) => (prev.showModal ? { ...prev, showModal: false } : prev))
    setCurrChildChunk({ childChunkInfo: detail, showModal: true })
    setCurrChunkId(detail.segment_id)
  }, [])

  const onCloseChildSegmentDetail = useCallback(() => {
    setCurrChildChunk((prev) => ({ ...prev, showModal: false }))
  }, [])

  const onChildSegmentDetailOpenChangeComplete = useCallback((open: boolean) => {
    if (open) return
    setCurrChildChunk((prev) => (prev.showModal ? prev : { showModal: false }))
  }, [])

  const onCloseNewSegmentModal = useCallback(() => {
    onNewSegmentModalChange(false)
  }, [onNewSegmentModalChange])

  const handleAddNewChildChunk = useCallback((parentChunkId: string) => {
    setShowNewChildSegmentModal(true)
    setCurrChunkId(parentChunkId)
  }, [])

  const onCloseNewChildChunkModal = useCallback(() => {
    setShowNewChildSegmentModal(false)
  }, [])

  const toggleCollapsed = useCallback(() => {
    setIsCollapsed((prev) => !prev)
  }, [])

  return {
    currSegment,
    onClickCard,
    onCloseSegmentDetail,
    onSegmentDetailOpenChangeComplete,
    currChildChunk,
    currChunkId,
    onClickSlice,
    onCloseChildSegmentDetail,
    onChildSegmentDetailOpenChangeComplete,
    onCloseNewSegmentModal,
    showNewChildSegmentModal,
    handleAddNewChildChunk,
    onCloseNewChildChunkModal,
    isCollapsed,
    toggleCollapsed,
  }
}
