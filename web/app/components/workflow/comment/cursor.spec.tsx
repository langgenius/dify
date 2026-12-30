import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { CommentCursor } from './cursor'

const mockState: {
  isCommentMode: boolean
  isCommentPlacing: boolean
  mousePosition: { elementX: number; elementY: number }
} = {
  isCommentMode: false,
  isCommentPlacing: false,
  mousePosition: {
    elementX: 10,
    elementY: 20,
  },
}

vi.mock('../store/workflow', () => ({
  useStore: (selector: (state: typeof mockState) => unknown) => selector(mockState),
}))

describe('CommentCursor', () => {
  beforeEach(() => {
    mockState.isCommentMode = false
    mockState.isCommentPlacing = false
    mockState.mousePosition = { elementX: 10, elementY: 20 }
  })

  it('renders nothing when not in comment mode', () => {
    mockState.isCommentMode = false

    const { container } = render(<CommentCursor />)

    expect(container).toBeEmptyDOMElement()
  })

  it('renders at current mouse position when in comment mode', () => {
    mockState.isCommentMode = true
    mockState.isCommentPlacing = false

    const { container } = render(<CommentCursor />)

    expect(container.firstElementChild).toHaveStyle({ left: '10px', top: '20px' })
  })

  it('renders nothing when comment is in placing mode', () => {
    mockState.isCommentMode = true
    mockState.isCommentPlacing = true

    const { container } = render(<CommentCursor />)

    expect(container).toBeEmptyDOMElement()
  })
})
