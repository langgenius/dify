import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vite-plus/test'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { MemberSelector } from '../member-selector'

const { mockMembersHook } = vi.hoisted(() => ({
  mockMembersHook: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.members.get': () => mockMembersHook(),
    }),
  }
})

const mockAccounts = [
  { id: '1', name: 'John Doe', email: 'john@example.com', avatar_url: '' },
  { id: '2', name: 'Jane Smith', email: 'jane@example.com', avatar_url: '' },
  { id: '3', name: 'Bob Wilson', email: 'bob@example.com', avatar_url: '' },
]

const getTrigger = () =>
  screen.getByRole('combobox', { name: 'workspaceMembers.members.transferModal.transferLabel' })

const getSearchInput = () => screen.getByRole('combobox', { name: 'common.operation.search' })

const openSelector = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(getTrigger())
  await screen.findByRole('option', { name: /Jane Smith/ })
}

describe('MemberSelector', () => {
  const mockOnSelect = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    mockMembersHook.mockResolvedValue({ accounts: mockAccounts })
  })

  it('should name the trigger with the visible label', () => {
    render(<MemberSelector onSelect={mockOnSelect} />)

    const label = screen.getByText('workspaceMembers.members.transferModal.transferLabel')
    expect(getTrigger()).toHaveAttribute('aria-labelledby', label.id)
  })

  it('should mark the trigger as empty while no member is chosen', async () => {
    render(<MemberSelector value="" onSelect={mockOnSelect} />)

    await waitFor(() => expect(getTrigger()).toHaveAttribute('data-placeholder'))
    expect(getTrigger()).toHaveTextContent(
      'workspaceMembers.members.transferModal.transferPlaceholder',
    )
  })

  it('should show the selected member on the trigger', async () => {
    render(<MemberSelector value="1" onSelect={mockOnSelect} />)

    await waitFor(() => expect(getTrigger()).toHaveTextContent('John Doe'))
    expect(getTrigger()).toHaveTextContent('john@example.com')
    expect(getTrigger()).not.toHaveAttribute('data-placeholder')
  })

  it('should show the placeholder when the value matches no member', async () => {
    const user = userEvent.setup()
    render(<MemberSelector value="nonexistent-id" onSelect={mockOnSelect} />)

    await openSelector(user)
    expect(getTrigger()).toHaveTextContent(
      'workspaceMembers.members.transferModal.transferPlaceholder',
    )
  })

  it('should list members without the excluded ones', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} exclude={['1']} />)

    await openSelector(user)

    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      expect.stringContaining('Jane Smith'),
      expect.stringContaining('Bob Wilson'),
    ])
  })

  it('should mark the selected member as selected', async () => {
    const user = userEvent.setup()
    render(<MemberSelector value="2" onSelect={mockOnSelect} />)

    await waitFor(() => expect(getTrigger()).toHaveTextContent('Jane Smith'))
    await openSelector(user)

    expect(screen.getByRole('option', { name: /Jane Smith/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByRole('option', { name: /Bob Wilson/ })).toHaveAttribute(
      'aria-selected',
      'false',
    )
  })

  it.each([
    { by: 'name', query: 'jANE', expected: 'Jane Smith' },
    { by: 'email', query: 'JOHN@', expected: 'John Doe' },
  ])('should filter members by $by ignoring case', async ({ query, expected }) => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await openSelector(user)
    await user.type(getSearchInput(), query)

    const options = screen.getAllByRole('option')
    expect(options).toHaveLength(1)
    expect(options[0]).toHaveTextContent(expected)
  })

  it('should find a member without a name by email', async () => {
    const user = userEvent.setup()
    mockMembersHook.mockResolvedValue({
      accounts: [
        ...mockAccounts,
        { id: '4', name: '', email: 'noname@example.com', avatar_url: '' },
      ],
    })
    render(<MemberSelector onSelect={mockOnSelect} />)

    await openSelector(user)
    await user.type(getSearchInput(), 'noname@')

    const options = screen.getAllByRole('option')
    expect(options).toHaveLength(1)
    expect(options[0]).toHaveTextContent('noname@example.com')
  })

  it('should show the empty state when no member matches the search', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await openSelector(user)
    await user.type(getSearchInput(), 'xyz-no-match-xyz')

    expect(screen.queryAllByRole('option')).toHaveLength(0)
    expect(screen.getByText('common.noData')).toBeInTheDocument()
  })

  it('should select a member on click and close the popup', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await openSelector(user)
    await user.click(screen.getByRole('option', { name: /Jane Smith/ }))

    expect(mockOnSelect).toHaveBeenCalledWith('2')
    await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())
  })

  it('should select the highlighted member with arrow keys and Enter and close the popup', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await openSelector(user)
    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')

    expect(mockOnSelect).toHaveBeenCalledWith('2')
    await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())
  })

  it('should open the popup with the Space key on the trigger', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    getTrigger().focus()
    await user.keyboard(' ')

    expect(await screen.findByRole('listbox')).toBeInTheDocument()
    expect(getTrigger()).toHaveAttribute('aria-expanded', 'true')
  })

  it('should clear the search when the popup reopens', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await openSelector(user)
    await user.type(getSearchInput(), 'Jane')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(getTrigger()).toHaveAttribute('aria-expanded', 'false'))
    expect(mockOnSelect).not.toHaveBeenCalled()

    await openSelector(user)
    expect(getSearchInput()).toHaveValue('')
    expect(screen.getAllByRole('option')).toHaveLength(3)
  })
})
