import { useEffect, useEffectEvent } from 'react'
import { useReactFlow } from 'reactflow'
import { useWorkflowStore } from './store/workflow'

const CommentManager = () => {
  const workflowStore = useWorkflowStore()
  const { screenToFlowPosition } = useReactFlow()

  const handleClick = useEffectEvent((e: MouseEvent) => {
    const { controlMode, pendingComment, isCommentPlacing } = workflowStore.getState()
    const target = e.target as HTMLElement
    const isInDropdown = target.closest('[data-mention-dropdown]')
    const isInCommentInput = target.closest('[data-comment-input]')
    const isOnCanvasPane = target.closest('.react-flow__pane')
    const pointed = () => screenToFlowPosition({ x: e.clientX, y: e.clientY })

    if (isCommentPlacing) {
      if (!isInDropdown && !isInCommentInput && isOnCanvasPane) {
        e.preventDefault()
        e.stopPropagation()
        workflowStore.setState({
          pendingComment: pointed(),
          isCommentPlacing: false,
        })
      }
      return
    }

    if (controlMode === 'comment') {
      // Only when clicking on the React Flow canvas pane (background),
      // and not inside comment input or its dropdown
      if (!isInDropdown && !isInCommentInput && isOnCanvasPane) {
        e.preventDefault()
        e.stopPropagation()
        if (pendingComment) workflowStore.getState().setPendingComment(null)
        else workflowStore.getState().setPendingComment(pointed())
      }
    }
  })

  const handleContextMenu = useEffectEvent(() => {
    const { isCommentPlacing } = workflowStore.getState()
    if (!isCommentPlacing) return
    workflowStore.setState({
      isCommentPlacing: false,
      isCommentQuickAdd: false,
    })
  })

  useEffect(() => {
    const onClick = (e: MouseEvent) => handleClick(e)
    const onContextMenu = () => handleContextMenu()
    window.addEventListener('click', onClick)
    window.addEventListener('contextmenu', onContextMenu)
    return () => {
      window.removeEventListener('click', onClick)
      window.removeEventListener('contextmenu', onContextMenu)
    }
  }, [])

  return null
}

export default CommentManager
