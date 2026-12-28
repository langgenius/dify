import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { useState } from 'react'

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
  onCloseSegmentDetailIfCurrent: (expectedSegmentId: string) => void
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

  const onClickCard = (detail: SegmentResponse, isEditMode = false) => {
    setCurrChildChunk((prev) => (prev.showModal ? { ...prev, showModal: false } : prev))
    setCurrSegment({ segInfo: detail, showModal: true, isEditMode })
  }

  const onCloseSegmentDetail = () => {
    setCurrSegment((prev) => ({ ...prev, showModal: false }))
  }

  const onCloseSegmentDetailIfCurrent = (expectedSegmentId: string) => {
    setCurrSegment((prev) =>
      prev.showModal && prev.segInfo?.id === expectedSegmentId
        ? { ...prev, showModal: false }
        : prev,
    )
  }

  const onSegmentDetailOpenChangeComplete = (open: boolean) => {
    if (open) return
    setCurrSegment((prev) => (prev.showModal ? prev : { showModal: false }))
  }

  const onClickSlice = (detail: ChildChunkResponse) => {
    setCurrSegment((prev) => (prev.showModal ? { ...prev, showModal: false } : prev))
    setCurrChildChunk({ childChunkInfo: detail, showModal: true })
    setCurrChunkId(detail.segment_id)
  }

  const onCloseChildSegmentDetail = () => {
    setCurrChildChunk((prev) => ({ ...prev, showModal: false }))
  }

  const onChildSegmentDetailOpenChangeComplete = (open: boolean) => {
    if (open) return
    setCurrChildChunk((prev) => (prev.showModal ? prev : { showModal: false }))
  }

  const onCloseNewSegmentModal = () => {
    onNewSegmentModalChange(false)
  }

  const handleAddNewChildChunk = (parentChunkId: string) => {
    setShowNewChildSegmentModal(true)
    setCurrChunkId(parentChunkId)
  }

  const onCloseNewChildChunkModal = () => {
    setShowNewChildSegmentModal(false)
  }

  const toggleCollapsed = () => {
    setIsCollapsed((prev) => !prev)
  }

  return {
    currSegment,
    onClickCard,
    onCloseSegmentDetail,
    onCloseSegmentDetailIfCurrent,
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
