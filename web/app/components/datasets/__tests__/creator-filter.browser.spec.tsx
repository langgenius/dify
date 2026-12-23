import type { WorkspaceMemberListItemResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { CreatorFilter } from '../creator-filter'
import { CREATOR_FILTER_MAX_SELECTION } from '../creator-filter-query'

const memberId = (index: number) => `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`

const createMember = (
  index: number,
  overrides: Partial<WorkspaceMemberListItemResponse> = {},
): WorkspaceMemberListItemResponse => ({
  id: memberId(index),
  name: `Member ${index}`,
  email: `member${index}@example.com`,
  avatar: '',
  avatar_url: '',
  role: 'normal',
  roles: [],
  last_active_at: 1731000000,
  last_login_at: 1731000000,
  created_at: 1731000000,
  member_status: 'active',
  status: 'active',
  ...overrides,
})

const ZOE_ID = memberId(1)
const ALICE_ID = memberId(2)
const BOB_ID = memberId(3)

const defaultAccounts: WorkspaceMemberListItemResponse[] = [
  createMember(1, { name: 'Zoe', email: 'zoe@example.com' }),
  createMember(2, { name: 'Alice', email: 'alice@example.com' }),
  createMember(3, { name: 'Bob', email: 'bob@example.com' }),
  createMember(4, { name: 'Pending Pat', email: 'pat@example.com', status: 'pending' }),
]

let accounts: WorkspaceMemberListItemResponse[] = defaultAccounts

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        members: {
          get: () => ({ accounts }),
        },
      },
    },
  },
})

function ControlledCreatorFilter({
  initialValue,
  onChange,
}: {
  initialValue?: string[]
  onChange?: (value: string[]) => void
}) {
  const [value, setValue] = useState<string[]>(() => initialValue ?? [])
  return (
    <CreatorFilter
      value={value}
      onChange={(nextValue) => {
        onChange?.(nextValue)
        setValue(nextValue)
      }}
    />
  )
}

const renderFilter = async (
  props: {
    initialValue?: string[]
    onChange?: (value: string[]) => void
  } = {},
) => {
  const { queryClient } = createConsoleQueryWrapper({
    accountProfile: { id: ALICE_ID, name: 'Alice', email: 'alice@example.com' },
  })
  const onChange = props.onChange ?? vi.fn()
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <ControlledCreatorFilter initialValue={props.initialValue} onChange={onChange} />
    </QueryClientTestProvider>,
  )
  const trigger = (count?: number) =>
    screen.getByRole('combobox', {
      name:
        count && count > 0
          ? `dataset.creatorFilter.creators: ${count}`
          : 'dataset.creatorFilter.creators',
    })
  const listbox = () => screen.getByRole('listbox', { name: 'dataset.creatorFilter.creators' })
  const searchbox = () =>
    screen.getByRole('searchbox', { name: 'app.studio.filters.searchCreators' })

  return { screen, queryClient, onChange, trigger, listbox, searchbox }
}

describe('CreatorFilter', () => {
  beforeEach(() => {
    accounts = defaultAccounts
  })

  it('searches and selects creators with the keyboard, keeping selections hidden by the search', async () => {
    const { screen, onChange, trigger, listbox, searchbox } = await renderFilter()

    await trigger().click()
    await expect.element(listbox()).toBeVisible()
    await expect.element(searchbox()).toHaveFocus()

    const options = screen.getByRole('option').elements()
    // The current user comes first and pending members are excluded.
    expect(options).toHaveLength(3)
    await expect.element(options[0]!).toHaveAccessibleName('Alice app.studio.filters.you')
    await expect.element(options[1]!).toHaveAccessibleName('Bob')
    await expect.element(options[2]!).toHaveAccessibleName('Zoe')

    await userEvent.keyboard('{ArrowDown}')
    await expect
      .element(screen.getByRole('option', { name: /Alice/ }))
      .toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{ArrowDown}')
    await expect
      .element(screen.getByRole('option', { name: 'Bob' }))
      .toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{Enter}')
    expect(onChange).toHaveBeenLastCalledWith([BOB_ID])
    await expect
      .element(screen.getByRole('option', { name: 'Bob' }))
      .toHaveAttribute('aria-selected', 'true')

    await searchbox().fill('zo')
    await expect.element(screen.getByRole('option', { name: 'Bob' })).not.toBeInTheDocument()
    await expect
      .element(screen.getByRole('option', { name: 'Zoe' }))
      .toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{Enter}')
    expect(onChange).toHaveBeenLastCalledWith([BOB_ID, ZOE_ID])
    await expect.element(searchbox()).toHaveValue('')

    await searchbox().fill('nobody')
    await expect.element(screen.getByText(/common\.operation\.noSearchResults/)).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(0)

    // `SelectClear` is aria-hidden by design, so locate the clear button within the input group.
    const clearQueryButton = searchbox().element().parentElement!.querySelector('button')!
    await userEvent.click(clearQueryButton)
    await expect.element(searchbox()).toHaveValue('')
    await expect.element(searchbox()).toHaveFocus()
    await expect.element(screen.getByRole('option', { name: 'Bob' })).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(3)

    await searchbox().fill('nobody')
    await expect.element(screen.getByText(/common\.operation\.noSearchResults/)).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect.element(listbox()).not.toBeInTheDocument()
    await expect.element(trigger(2)).toHaveFocus()
    await expect.element(trigger(2)).not.toHaveAttribute('data-placeholder')

    await trigger(2).click()
    await expect.element(listbox()).toBeVisible()
    await expect.element(searchbox()).toHaveValue('')
    expect(screen.getByRole('option').elements()).toHaveLength(3)
  })

  it.each([
    { by: 'name', query: 'aLi', expected: 'Alice app.studio.filters.you', excluded: 'Bob' },
    { by: 'email', query: 'ZOE@', expected: 'Zoe', excluded: 'Zoe Other' },
  ])(
    'matches creators case-insensitively by $by without polluting option text',
    async ({ query, expected, excluded }) => {
      accounts = [
        ...defaultAccounts,
        createMember(5, { name: 'Zoe Other', email: 'other@example.com' }),
      ]
      const { screen, trigger, listbox, searchbox } = await renderFilter()

      await trigger().click()
      await expect.element(listbox()).toBeVisible()
      await searchbox().fill(query)

      await expect.element(screen.getByRole('option', { name: expected })).toBeVisible()
      await expect.element(screen.getByRole('option', { name: excluded })).not.toBeInTheDocument()
      expect(screen.getByRole('option').elements()).toHaveLength(1)
    },
  )

  it('blocks new creators at the selection limit while selected creators can still be removed', async () => {
    const unknownSelections = Array.from(
      { length: CREATOR_FILTER_MAX_SELECTION - 1 },
      (_, index) => `removed-member-${index}`,
    )
    const { screen, onChange, trigger } = await renderFilter({
      initialValue: [ZOE_ID, ...unknownSelections],
    })

    await trigger(CREATOR_FILTER_MAX_SELECTION).click()

    const bob = screen.getByRole('option', { name: 'Bob' })
    await expect.element(bob).toHaveAttribute('aria-disabled', 'true')
    await expect
      .element(bob)
      .toHaveAccessibleDescription(
        `dataset.creatorFilter.maxCreators: ${CREATOR_FILTER_MAX_SELECTION}`,
      )

    await userEvent.keyboard('{ArrowDown}')
    await expect
      .element(screen.getByRole('option', { name: /Alice/ }))
      .toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{ArrowDown}')
    await expect.element(bob).toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{Enter}')
    expect(onChange).not.toHaveBeenCalled()

    await screen.getByRole('option', { name: 'Zoe' }).click()
    expect(onChange).toHaveBeenLastCalledWith(unknownSelections)
    await expect.element(bob).not.toHaveAttribute('aria-disabled')

    await bob.click()
    expect(onChange).toHaveBeenLastCalledWith([...unknownSelections, BOB_ID])
  })

  it('clears the selection from outside the popup and keeps focus on the filter', async () => {
    const { screen, onChange, trigger } = await renderFilter({
      initialValue: [ZOE_ID],
    })

    await screen.getByRole('button', { name: 'app.studio.filters.reset' }).click()

    expect(onChange).toHaveBeenLastCalledWith([])
    await expect.element(trigger()).toHaveFocus()
    await expect.element(trigger()).toHaveAttribute('data-placeholder')
    await expect
      .element(screen.getByRole('button', { name: 'app.studio.filters.reset' }))
      .not.toBeInTheDocument()
  })

  it('shows loading state while members are pending and enables search once loaded', async () => {
    const held = hold(fake.console.workspaces.current.members.get)
    const { screen, trigger, listbox, searchbox } = await renderFilter()

    await held.arrived
    await trigger().click()

    await expect.element(screen.getByRole('status')).toHaveTextContent('common.loading')
    await expect.element(searchbox()).toBeDisabled()

    held.release()

    await expect.element(listbox()).toBeVisible()
    await expect.element(searchbox()).toBeEnabled()
    expect(screen.getByRole('option').elements()).toHaveLength(3)
  })

  it('offers a retry for initial and cached refresh failures', async () => {
    fake.console.workspaces.current.members.get.mockRejectedValueOnce(
      apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'members unavailable' }),
    )
    const { screen, queryClient, trigger, listbox, searchbox } = await renderFilter()

    await trigger().click()
    const initialError = screen.getByRole('alert')
    await expect.element(initialError).toBeVisible()
    await expect.element(searchbox()).toBeDisabled()

    await initialError.getByRole('button', { name: 'common.operation.retry' }).click()
    await expect.element(listbox()).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(3)

    // A later background refresh fails while the loaded members stay visible.
    fake.console.workspaces.current.members.get.mockRejectedValueOnce(
      apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'members unavailable' }),
    )
    await queryClient.refetchQueries({
      queryKey: consoleQuery.workspaces.current.members.get.key(),
    })

    const refreshError = screen.getByRole('alert')
    await expect.element(refreshError).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(3)

    await refreshError.getByRole('button', { name: 'common.operation.retry' }).click()
    await expect.element(screen.getByRole('alert')).not.toBeInTheDocument()
    expect(fake.console.workspaces.current.members.get).toHaveBeenCalledTimes(4)
  })
})
