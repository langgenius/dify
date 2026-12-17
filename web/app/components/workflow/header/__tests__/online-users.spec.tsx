import type { CursorPosition } from '../../collaboration/types/collaboration'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderEditor as render } from '@/app/components/workflow/editor-resource/__tests__/render'
import OnlineUsers from '../online-users'

let cursors: Record<string, CursorPosition>
const setCenter = vi.fn()

vi.mock('@tanstack/react-query', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@tanstack/react-query')>()),
  useSuspenseQuery: () => ({ data: { id: 'self', name: 'Me' } }),
}))

vi.mock('reactflow', () => ({
  useReactFlow: () => ({ setCenter }),
}))

vi.mock('../../hooks-store/store', () => ({
  useHooksStore: (selector: (state: { accessControl: { canEdit: boolean } }) => unknown) =>
    selector({ accessControl: { canEdit: true } }),
}))

vi.mock('../../collaboration/hooks/use-collaboration', () => ({
  useCollaboration: () => ({
    cursors,
    isEnabled: true,
    onlineUsers: [
      { user_id: 'self', username: 'Me', avatar: '', sid: 'self-session' },
      { user_id: 'remote', username: 'Remote editor', avatar: '', sid: 'remote-session' },
    ],
  }),
}))

vi.mock('../../collaboration/core/collaboration-manager', () => ({
  collaborationManager: {},
}))

describe('OnlineUsers', () => {
  beforeEach(() => {
    cursors = { remote: { x: 10, y: 20, userId: 'remote', timestamp: 1 } }
    setCenter.mockClear()
  })

  it('jumps to the latest remote cursor when an avatar is clicked', async () => {
    const user = userEvent.setup()
    const { rerender } = render(<OnlineUsers />)

    cursors = { remote: { x: 40, y: 50, userId: 'remote', timestamp: 2 } }
    rerender(<OnlineUsers />)
    await user.click(screen.getByRole('button', { name: 'Remote editor' }))

    expect(setCenter).toHaveBeenCalledWith(40, 50, { zoom: 1, duration: 800 })
  })
})
