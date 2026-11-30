import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { vi } from 'vite-plus/test'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { MemberSelector } from '../member-selector'

const { mockPaginatedMembers } = vi.hoisted(() => ({
  mockPaginatedMembers: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.members.paginated.get': (input: unknown) => mockPaginatedMembers(input),
    }),
  }
})

type MockMember = {
  id: string
  name: string
  email: string
  avatar: string
  avatar_url: string
}

const mockAccounts: MockMember[] = [
  { id: '1', name: 'John Doe', email: 'john@example.com', avatar: '', avatar_url: '' },
  { id: '2', name: 'Jane Smith', email: 'jane@example.com', avatar: '', avatar_url: '' },
  { id: '3', name: 'Bob Wilson', email: 'bob@example.com', avatar: '', avatar_url: '' },
]

const createPaginatedHandler =
  (source: MockMember[]) =>
  async (input?: { query?: { page?: number; limit?: number; keyword?: string } }) => {
    const page = input?.query?.page ?? 1
    const limit = input?.query?.limit ?? 20
    const keyword = input?.query?.keyword?.trim().toLowerCase()
    const filtered = keyword
      ? source.filter(
          (account) =>
            account.name.toLowerCase().includes(keyword) ||
            account.email.toLowerCase().includes(keyword),
        )
      : source
    const start = (page - 1) * limit
    const data = filtered.slice(start, start + limit)
    return {
      data,
      total: filtered.length,
      workspace_total: source.length,
      workspace_pending: 0,
      page,
      limit,
      has_more: start + data.length < filtered.length,
    }
  }

const getTrigger = () =>
  screen.getByRole('button', {
    name: 'workspaceMembers.members.transferModal.transferPlaceholder',
  })

const getMemberButtons = () =>
  screen.getAllByRole('button', {
    name: /@example\.com/,
  })

describe('MemberSelector', () => {
  const mockOnSelect = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    mockPaginatedMembers.mockImplementation(createPaginatedHandler(mockAccounts))
  })

  it('should render selected member info', async () => {
    render(<MemberSelector value="1" onSelect={mockOnSelect} />)
    expect(
      await screen.findByRole('button', {
        name: /John Doe.*john@example\.com/,
      }),
    ).toBeInTheDocument()
    expect(mockPaginatedMembers).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({ page: 1, limit: 20, include_roles: false }),
      }),
    )
  })

  it('should open dropdown and show filtered list on click', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} exclude={['1']} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })

    const items = getMemberButtons()
    expect(items).toHaveLength(2) // Jane and Bob (John excluded)
    expect(screen.queryByText('John Doe')).not.toBeInTheDocument()
    expect(screen.getByText('Jane Smith')).toBeInTheDocument()
  })

  it('should filter list by server search value', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    await user.type(screen.getByRole('searchbox', { name: 'common.operation.search' }), 'Jane')

    await waitFor(() => {
      expect(mockPaginatedMembers).toHaveBeenCalledWith(
        expect.objectContaining({
          query: expect.objectContaining({
            page: 1,
            limit: 20,
            include_roles: false,
            keyword: 'Jane',
          }),
        }),
      )
      expect(getMemberButtons()).toHaveLength(1)
    })
    expect(screen.getByText('Jane Smith')).toBeInTheDocument()
    expect(screen.queryByText('Bob Wilson')).not.toBeInTheDocument()
  })

  it('should call onSelect and close dropdown when an item is clicked', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    await user.click(screen.getByRole('button', { name: /Jane Smith.*jane@example\.com/ }))

    expect(mockOnSelect).toHaveBeenCalledWith('2')
    await waitFor(() => {
      expect(
        screen.queryByRole('searchbox', { name: 'common.operation.search' }),
      ).not.toBeInTheDocument()
    })
  })

  it('should keep displaying a member selected from search results after closing', async () => {
    const user = userEvent.setup()
    const extraMember: MockMember = {
      id: '25',
      name: 'Zoe Page',
      email: 'zoe@example.com',
      avatar: '',
      avatar_url: '',
    }
    const largeRoster: MockMember[] = [
      ...Array.from({ length: 24 }, (_, index) => ({
        id: String(index + 1),
        name: `Member ${index + 1}`,
        email: `member${index + 1}@example.com`,
        avatar: '',
        avatar_url: '',
      })),
      extraMember,
    ]
    mockPaginatedMembers.mockImplementation(createPaginatedHandler(largeRoster))

    function ControlledSelector() {
      const [value, setValue] = useState('')
      return (
        <MemberSelector
          value={value}
          onSelect={(nextValue) => {
            mockOnSelect(nextValue)
            setValue(nextValue)
          }}
        />
      )
    }

    render(<ControlledSelector />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Member 1.*member1@example\.com/ })
    await user.type(screen.getByRole('searchbox', { name: 'common.operation.search' }), 'Zoe')

    const zoeOption = await screen.findByRole('button', { name: /Zoe Page.*zoe@example\.com/ })
    await user.click(zoeOption)

    expect(mockOnSelect).toHaveBeenCalledWith('25')
    await waitFor(() => {
      expect(
        screen.queryByRole('searchbox', { name: 'common.operation.search' }),
      ).not.toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /Zoe Page.*zoe@example\.com/ })).toBeInTheDocument()
  })

  it('should filter list by email when name does not match', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    await user.type(screen.getByRole('searchbox', { name: 'common.operation.search' }), 'john@')

    await waitFor(() => {
      expect(getMemberButtons()).toHaveLength(1)
    })
    expect(screen.getByText('John Doe')).toBeInTheDocument()
    expect(screen.queryByText('Jane Smith')).not.toBeInTheDocument()
  })

  it('should show placeholder when value does not match any account', async () => {
    render(<MemberSelector value="nonexistent-id" onSelect={mockOnSelect} />)

    await waitFor(() => {
      expect(mockPaginatedMembers).toHaveBeenCalled()
    })
    expect(getTrigger()).toBeInTheDocument()
  })

  it('should filter by email when account name is empty', async () => {
    const user = userEvent.setup()
    mockPaginatedMembers.mockImplementation(
      createPaginatedHandler([
        ...mockAccounts,
        { id: '4', name: '', email: 'noname@example.com', avatar: '', avatar_url: '' },
      ]),
    )
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    await user.type(screen.getByRole('searchbox', { name: 'common.operation.search' }), 'noname@')

    await waitFor(() => {
      expect(getMemberButtons()).toHaveLength(1)
    })
    expect(screen.getByText('noname@example.com')).toBeInTheDocument()
  })

  it('should show empty state when neither name nor email contains search value', async () => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    await user.type(
      screen.getByRole('searchbox', { name: 'common.operation.search' }),
      'xyz-no-match-xyz',
    )

    expect(await screen.findByRole('status')).toHaveTextContent('common.dynamicSelect.noData')
    expect(screen.queryAllByRole('button', { name: /@example\.com/ })).toHaveLength(0)
  })

  it('should show an error alert when the initial member page fails to load', async () => {
    const user = userEvent.setup()
    mockPaginatedMembers.mockRejectedValueOnce(new Error('network error'))
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())

    expect(await screen.findByRole('alert')).toHaveTextContent('common.dynamicSelect.error')
  })

  it.each([
    ['Enter', '{Enter}'],
    ['Space', ' '],
  ])('should open the dropdown with the %s key', async (_, key) => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    const trigger = getTrigger()
    trigger.focus()
    await user.keyboard(key)

    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    expect(getMemberButtons()).toHaveLength(3)
  })

  it.each([
    ['Enter', '{Enter}'],
    ['Space', ' '],
  ])('should select a member with the %s key', async (_, key) => {
    const user = userEvent.setup()
    render(<MemberSelector onSelect={mockOnSelect} />)

    await user.click(getTrigger())
    await screen.findByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    const jane = screen.getByRole('button', { name: /Jane Smith.*jane@example\.com/ })
    jane.focus()
    await user.keyboard(key)

    expect(mockOnSelect).toHaveBeenCalledWith('2')
    expect(
      screen.queryByRole('searchbox', { name: 'common.operation.search' }),
    ).not.toBeInTheDocument()
  })
})
