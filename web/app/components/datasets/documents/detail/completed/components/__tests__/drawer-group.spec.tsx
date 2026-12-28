import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { ComponentProps } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChunkingMode } from '@/models/datasets'
import { DrawerGroup } from '../drawer-group'

// boundary: child drawer editors have independent suites; this spec verifies DrawerGroup's fullscreen state and reset coordination.
vi.mock('../../segment-detail', () => ({
  SegmentDetail: ({
    fullScreen,
    onToggleFullScreen,
  }: {
    fullScreen?: boolean
    onToggleFullScreen?: () => void
  }) => (
    <div data-testid="segment-detail" data-fullscreen={String(Boolean(fullScreen))}>
      <button type="button" onClick={onToggleFullScreen}>
        Toggle segment fullscreen
      </button>
    </div>
  ),
}))

// boundary: child drawer editors have independent suites; this spec verifies DrawerGroup's fullscreen state and reset coordination.
vi.mock('@/app/components/datasets/documents/detail/new-segment', () => ({
  default: ({
    fullScreen,
    onToggleFullScreen,
  }: {
    fullScreen?: boolean
    onToggleFullScreen?: () => void
  }) => (
    <div data-testid="new-segment" data-fullscreen={String(Boolean(fullScreen))}>
      <button type="button" onClick={onToggleFullScreen}>
        Toggle new segment fullscreen
      </button>
    </div>
  ),
}))

// boundary: child drawer editors have independent suites; this spec verifies DrawerGroup's fullscreen state and reset coordination.
vi.mock('../../child-segment-detail', () => ({
  default: ({
    fullScreen,
    onToggleFullScreen,
  }: {
    fullScreen?: boolean
    onToggleFullScreen?: () => void
  }) => (
    <div data-testid="child-segment-detail" data-fullscreen={String(Boolean(fullScreen))}>
      <button type="button" onClick={onToggleFullScreen}>
        Toggle child fullscreen
      </button>
    </div>
  ),
}))

// boundary: child drawer editors have independent suites; this spec verifies DrawerGroup's fullscreen state and reset coordination.
vi.mock('../../new-child-segment', () => ({
  default: ({
    fullScreen,
    onToggleFullScreen,
  }: {
    fullScreen?: boolean
    onToggleFullScreen?: () => void
  }) => (
    <div data-testid="new-child-segment" data-fullscreen={String(Boolean(fullScreen))}>
      <button type="button" onClick={onToggleFullScreen}>
        Toggle new child fullscreen
      </button>
    </div>
  ),
}))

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
  indexing_at: 1700000100,
  completed_at: 1700000200,
  error: null,
  stopped_at: 0,
  answer: null,
  summary: null,
  updated_by: null,
  updated_at: 1700000000,
  attachments: [],
  child_chunks: [],
}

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

function createProps(
  overrides: Partial<ComponentProps<typeof DrawerGroup>> = {},
): ComponentProps<typeof DrawerGroup> {
  return {
    currSegment: { showModal: false },
    onCloseSegmentDetail: vi.fn(),
    onSegmentDetailOpenChangeComplete: vi.fn(),
    onUpdateSegment: vi.fn().mockResolvedValue(undefined),
    showNewSegmentModal: false,
    onCloseNewSegmentModal: vi.fn(),
    onSaveNewSegment: vi.fn(),
    viewNewlyAddedChunk: vi.fn(),
    currChildChunk: { showModal: false },
    currChunkId: 'segment-1',
    onCloseChildSegmentDetail: vi.fn(),
    onChildSegmentDetailOpenChangeComplete: vi.fn(),
    onUpdateChildChunk: vi.fn().mockResolvedValue(undefined),
    showNewChildSegmentModal: false,
    onCloseNewChildChunkModal: vi.fn(),
    onSaveNewChildChunk: vi.fn(),
    viewNewlyAddedChildChunk: vi.fn(),
    docForm: ChunkingMode.text,
    ...overrides,
  }
}

it('toggles fullscreen and resets it once the last open drawer finishes closing', async () => {
  const user = userEvent.setup()
  const onSegmentDetailOpenChangeComplete = vi.fn()
  const props = createProps({
    currSegment: { segInfo: segment, showModal: true },
    onSegmentDetailOpenChangeComplete,
  })
  const { rerender } = render(<DrawerGroup {...props} />)

  expect(screen.getByTestId('segment-detail')).toHaveAttribute('data-fullscreen', 'false')

  await user.click(screen.getByRole('button', { name: 'Toggle segment fullscreen' }))
  expect(screen.getByTestId('segment-detail')).toHaveAttribute('data-fullscreen', 'true')

  rerender(<DrawerGroup {...props} currSegment={{ segInfo: segment, showModal: false }} />)
  expect(onSegmentDetailOpenChangeComplete).toHaveBeenCalledWith(false)

  rerender(<DrawerGroup {...props} currSegment={{ segInfo: segment, showModal: true }} />)
  expect(screen.getByTestId('segment-detail')).toHaveAttribute('data-fullscreen', 'false')
})

it('preserves fullscreen when switching from segment detail to child segment detail', async () => {
  const user = userEvent.setup()
  const onSegmentDetailOpenChangeComplete = vi.fn()
  const props = createProps({
    currSegment: { segInfo: segment, showModal: true },
    onSegmentDetailOpenChangeComplete,
  })
  const { rerender } = render(<DrawerGroup {...props} />)

  await user.click(screen.getByRole('button', { name: 'Toggle segment fullscreen' }))
  expect(screen.getByTestId('segment-detail')).toHaveAttribute('data-fullscreen', 'true')

  rerender(
    <DrawerGroup
      {...props}
      currSegment={{ segInfo: segment, showModal: false }}
      currChildChunk={{ childChunkInfo: childChunk, showModal: true }}
    />,
  )

  expect(onSegmentDetailOpenChangeComplete).toHaveBeenCalledWith(false)
  expect(screen.getByTestId('child-segment-detail')).toHaveAttribute('data-fullscreen', 'true')
})

it('resets fullscreen when a new chunk drawer closes as the only open drawer', async () => {
  const user = userEvent.setup()
  const props = createProps({ showNewChildSegmentModal: true })
  const { rerender } = render(<DrawerGroup {...props} />)

  await user.click(screen.getByRole('button', { name: 'Toggle new child fullscreen' }))
  expect(screen.getByTestId('new-child-segment')).toHaveAttribute('data-fullscreen', 'true')

  rerender(<DrawerGroup {...props} showNewChildSegmentModal={false} />)
  rerender(<DrawerGroup {...props} showNewChildSegmentModal={true} />)

  expect(screen.getByTestId('new-child-segment')).toHaveAttribute('data-fullscreen', 'false')
})
