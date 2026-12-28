import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { render as renderWithConsoleState } from '@/test/console/render'
import CreatorsFilter from '../creators-filter'

// boundary: isolate workspace member fetching to deterministic accounts
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.members.get': async () => ({
        accounts: [
          {
            id: 'member-1',
            name: 'Zoe',
            email: 'zoe@example.com',
            avatar_url: null,
            status: 'active',
          },
          {
            id: 'member-2',
            name: 'Alice',
            email: 'alice@example.com',
            avatar_url: null,
            status: 'active',
          },
          {
            id: 'member-3',
            name: 'Bob',
            email: 'bob@example.com',
            avatar_url: null,
            status: 'active',
          },
          {
            id: 'member-4',
            name: 'Pending User',
            email: 'pending@example.com',
            avatar_url: null,
            status: 'pending',
          },
          {
            id: 'member-5',
            name: 'Charlie',
            email: 'charlie@example.com',
            avatar_url: null,
            status: 'active',
          },
          {
            id: 'member-6',
            name: 'Robin',
            email: 'robin@example.com',
            avatar_url: null,
            status: 'active',
          },
          {
            id: 'member-7',
            name: 'Zoe Other',
            email: 'other@example.com',
            avatar_url: null,
            status: 'active',
          },
        ],
      }),
    }),
  }
})

const mockOnChange = vi.hoisted(() => vi.fn())

const render = (ui: Parameters<typeof renderWithConsoleState>[0]) =>
  renderWithConsoleState(ui, {
    wrapper: createConsoleQueryWrapper({ accountProfile: { id: 'member-2' } }).wrapper,
  })

const StatefulCreatorsFilter = ({ initialValue }: { initialValue: string[] }) => {
  const [value, setValue] = useState(initialValue)
  return <CreatorsFilter value={value} onChange={setValue} />
}

describe('CreatorsFilter', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should sort the current user first and filter out pending members', async () => {
    const user = userEvent.setup()
    render(<CreatorsFilter value={[]} onChange={mockOnChange} />)

    await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))

    await screen.findByRole('option', { name: /Alice/ })
    const options = screen.getAllByRole('option')

    expect(options.map((option) => option.textContent)).toEqual([
      expect.stringContaining('Alice'),
      expect.stringContaining('Bob'),
      expect.stringContaining('Charlie'),
      expect.stringContaining('Robin'),
      expect.stringContaining('Zoe'),
      expect.stringContaining('Zoe Other'),
    ])
    expect(screen.getByText('app.studio.filters.you')).toBeInTheDocument()
    expect(screen.queryByText('Pending User')).not.toBeInTheDocument()
  })

  it('should search creators, show empty state, clear the query, and select a creator', async () => {
    const user = userEvent.setup()
    render(<CreatorsFilter value={[]} onChange={mockOnChange} />)

    await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))
    const searchInput = screen.getByRole('searchbox', {
      name: 'app.studio.filters.searchCreators',
    })
    await user.type(searchInput, 'rob')

    const robinOption = await screen.findByRole('option', { name: 'Robin' })
    expect(robinOption).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Bob' })).not.toBeInTheDocument()
    await waitFor(() => {
      expect(searchInput).toHaveAttribute('aria-activedescendant', robinOption.id)
    })

    const emptyMessagePattern =
      /^common\.operation\.noSearchResults:\{"content":"app\.studio\.filters\.creators"\}\u2060?$/
    await user.clear(searchInput)
    await user.type(searchInput, 'nobody')
    expect(await screen.findByText(emptyMessagePattern)).toBeInTheDocument()
    expect(screen.queryAllByRole('option')).toHaveLength(0)

    // `SelectClear` is aria-hidden by design, so locate the clear button within the input group.
    const clearQueryButton = searchInput.parentElement?.querySelector('button')
    expect(clearQueryButton).toBeInstanceOf(HTMLButtonElement)
    await user.click(clearQueryButton!)

    expect(searchInput).toHaveValue('')
    expect(searchInput).toHaveFocus()
    expect(screen.queryByText(emptyMessagePattern)).not.toBeInTheDocument()
    expect(screen.getAllByRole('option')).toHaveLength(6)

    await user.click(screen.getByRole('option', { name: 'Bob' }))

    expect(mockOnChange).toHaveBeenCalledWith(['member-3'])
  })

  it.each([
    { by: 'name', query: 'aLi', expected: 'Alice app.studio.filters.you', excluded: 'Bob' },
    { by: 'email', query: 'ZOE@', expected: 'Zoe', excluded: 'Zoe Other' },
  ])(
    'should match creators case-insensitively by $by without polluting option text',
    async ({ query, expected, excluded }) => {
      const user = userEvent.setup()
      render(<CreatorsFilter value={[]} onChange={mockOnChange} />)

      await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))
      await screen.findByRole('option', { name: excluded })
      const searchInput = screen.getByRole('searchbox', {
        name: 'app.studio.filters.searchCreators',
      })
      await user.type(searchInput, query)

      expect(await screen.findByRole('option', { name: expected })).toBeInTheDocument()
      expect(screen.queryByRole('option', { name: excluded })).not.toBeInTheDocument()
      expect(screen.getAllByRole('option')).toHaveLength(1)
    },
  )

  it('should return focus to the trigger after clearing creators from the filter chip', async () => {
    const user = userEvent.setup()
    render(<StatefulCreatorsFilter initialValue={['member-2', 'member-3']} />)

    const trigger = screen.getByRole('combobox', { name: 'app.studio.filters.creators' })
    const triggerReset = screen.getByRole('button', { name: 'app.studio.filters.reset' })

    expect(trigger).not.toContainElement(triggerReset)
    expect(trigger).not.toHaveAttribute('data-placeholder')
    expect(trigger).toHaveAccessibleDescription('common.dynamicSelect.selected:{"count":2}')

    await user.click(triggerReset)

    expect(trigger).toHaveFocus()
    expect(trigger).toHaveAttribute('data-placeholder')
    expect(trigger).not.toHaveAttribute('aria-describedby')
    expect(
      screen.queryByRole('button', { name: 'app.studio.filters.reset' }),
    ).not.toBeInTheDocument()
  })

  it('should preserve unavailable creator ids when removing an available creator', async () => {
    const user = userEvent.setup()
    render(
      <CreatorsFilter value={['missing-member', 'member-2', 'member-3']} onChange={mockOnChange} />,
    )

    await user.click(screen.getByRole('combobox', { name: 'app.studio.filters.creators' }))
    const aliceOption = await screen.findByRole('option', { name: /Alice/ })
    expect(aliceOption).toHaveAttribute('aria-selected', 'true')

    await user.click(aliceOption)

    expect(mockOnChange).toHaveBeenCalledWith(['missing-member', 'member-3'])
  })

  async function renderCreatorsTrigger(value: string[], visibleInitials: string[]) {
    render(<CreatorsFilter value={value} onChange={mockOnChange} />)

    const trigger = screen.getByRole('combobox', { name: 'app.studio.filters.creators' })
    for (const initial of visibleInitials) {
      expect(await within(trigger).findByText(initial, { exact: true })).toBeInTheDocument()
    }
    expect(trigger).toHaveAccessibleDescription(
      `common.dynamicSelect.selected:{"count":${value.length}}`,
    )
    expect(within(trigger).queryByText('C', { exact: true })).not.toBeInTheDocument()
    expect(within(trigger).queryByText('R', { exact: true })).not.toBeInTheDocument()
    return trigger
  }

  it.each([
    { value: ['member-2'], visibleInitials: ['A'] },
    { value: ['member-2', 'member-3', 'member-1'], visibleInitials: ['A', 'B', 'Z'] },
  ])(
    'hides the overflow count when all $value.length selected creators fit',
    async ({ value, visibleInitials }) => {
      const trigger = await renderCreatorsTrigger(value, visibleInitials)
      expect(within(trigger).queryByText(/^\+\d+$/)).not.toBeInTheDocument()
    },
  )

  it.each([
    {
      value: ['member-2', 'member-3', 'member-1', 'member-5'],
      visibleInitials: ['A', 'B', 'Z'],
      remainingCount: 1,
    },
    {
      value: ['member-2', 'member-3', 'member-1', 'member-5', 'member-6'],
      visibleInitials: ['A', 'B', 'Z'],
      remainingCount: 2,
    },
  ])(
    'shows only the $remainingCount undisplayed creators in the overflow count',
    async ({ value, visibleInitials, remainingCount }) => {
      const trigger = await renderCreatorsTrigger(value, visibleInitials)
      expect(within(trigger).getByText(`+${remainingCount}`)).toBeInTheDocument()
    },
  )

  it('should expose a named filterable select popup and support keyboard selection', async () => {
    const user = userEvent.setup()
    render(<CreatorsFilter value={[]} onChange={mockOnChange} />)

    const trigger = screen.getByRole('combobox', { name: 'app.studio.filters.creators' })
    await user.click(trigger)

    const popup = screen.getByRole('dialog', { name: 'app.studio.filters.creators' })
    const listbox = within(popup).getByRole('listbox', { name: 'app.studio.filters.creators' })
    const searchInput = within(popup).getByRole('searchbox', {
      name: 'app.studio.filters.searchCreators',
    })
    expect(await within(listbox).findByRole('option', { name: /Alice/ })).toHaveAttribute(
      'aria-selected',
      'false',
    )

    await waitFor(() => expect(searchInput).toHaveFocus())
    await user.keyboard('{ArrowDown}{Enter}')

    expect(mockOnChange).toHaveBeenCalledWith(['member-2'])

    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'app.studio.filters.creators' }),
      ).not.toBeInTheDocument(),
    )
    expect(trigger).toHaveFocus()
  })
})
