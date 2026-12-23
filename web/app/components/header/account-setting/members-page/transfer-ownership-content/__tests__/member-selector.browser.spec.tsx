import type { WorkspaceMemberListItemResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Dialog, DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { setupFakeApi } from '@/test/fake-api'
import { TransferOwnershipContent } from '../index'
import { MemberSelector } from '../member-selector'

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

const OWNER_ID = memberId(1)
const JANE_ID = memberId(2)
const OTHER_JOHN_ID = memberId(4)

const defaultAccounts: WorkspaceMemberListItemResponse[] = [
  createMember(1, { name: 'John Doe', email: 'john@example.com', role: 'owner' }),
  createMember(2, { name: 'Jane Smith', email: 'jane@example.com', role: 'admin' }),
  createMember(3, { name: 'Bob Wilson', email: 'bob@example.com' }),
  createMember(4, { name: 'John Smith', email: 'other@example.com' }),
]

let accounts: WorkspaceMemberListItemResponse[] = defaultAccounts

setupFakeApi({
  console: {
    workspaces: {
      current: {
        members: {
          get: () => ({ accounts }),
          sendOwnerTransferConfirmEmail: {
            post: () => ({ data: 'step-token', result: 'success' }),
          },
          ownerTransferCheck: {
            post: () => ({ email: 'john@example.com', is_valid: true, token: 'final-token' }),
          },
        },
      },
    },
  },
})

beforeEach(() => {
  accounts = defaultAccounts
})

const renderSelector = async (props: {
  value?: string
  onSelect?: (value: string) => void
  exclude?: readonly string[]
}) => {
  const { queryClient } = createConsoleQueryWrapper()
  const onSelect = props.onSelect ?? vi.fn()
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <MemberSelector value={props.value} onSelect={onSelect} exclude={props.exclude} />
    </QueryClientTestProvider>,
  )
  const trigger = screen.getByRole('combobox', {
    name: 'workspaceMembers.members.transferModal.transferLabel',
  })
  const searchbox = () => screen.getByRole('searchbox', { name: 'common.operation.search' })
  const open = async () => {
    await trigger.click()
    await expect.element(screen.getByRole('listbox')).toBeVisible()
    await expect.element(searchbox()).toHaveFocus()
  }
  return { screen, trigger, searchbox, open, onSelect }
}

describe('MemberSelector', () => {
  it('names the trigger from the visible transfer label and focuses it when the label is clicked', async () => {
    const { screen, trigger } = await renderSelector({})
    const label = screen.getByText('workspaceMembers.members.transferModal.transferLabel')

    await expect.element(label).toBeVisible()
    await expect.element(trigger).toHaveAttribute('aria-labelledby', label.element().id)

    await label.click()
    await expect.element(trigger).toHaveFocus()
  })

  it.each([
    { caseName: 'empty', value: '' },
    { caseName: 'unmatched', value: memberId(99) },
  ])('shows placeholder state when value is $caseName', async ({ value }) => {
    const { screen, trigger, open } = await renderSelector({ value })

    await open()
    await expect.element(screen.getByRole('option', { name: /Jane Smith/ })).toBeVisible()
    await expect.element(trigger).toHaveAttribute('data-placeholder')
    await expect
      .element(trigger)
      .toHaveTextContent('workspaceMembers.members.transferModal.transferPlaceholder')
  })

  it('displays the selected member identity on the trigger and marks it selected in the list', async () => {
    const { screen, trigger, open } = await renderSelector({ value: JANE_ID })

    await expect.element(trigger).toMatchTextContent(/Jane Smith/)
    await expect.element(trigger).toMatchTextContent(/jane@example\.com/)
    await expect.element(trigger).not.toHaveAttribute('data-placeholder')

    await open()
    await expect
      .element(screen.getByRole('option', { name: /Jane Smith/ }))
      .toHaveAttribute('aria-selected', 'true')
    await expect
      .element(screen.getByRole('option', { name: /Bob Wilson/ }))
      .toHaveAttribute('aria-selected', 'false')
  })

  it('omits excluded members from the list', async () => {
    const { screen, open } = await renderSelector({ exclude: [OWNER_ID, OTHER_JOHN_ID] })

    await open()
    await expect.element(screen.getByRole('option', { name: /Jane Smith/ })).toBeVisible()
    await expect.element(screen.getByRole('option', { name: /Bob Wilson/ })).toBeVisible()
    await expect.element(screen.getByRole('option', { name: /John Doe/ })).not.toBeInTheDocument()
    await expect.element(screen.getByRole('option', { name: /John Smith/ })).not.toBeInTheDocument()
  })

  it.each([
    { by: 'name', query: 'jANE', expected: /Jane Smith/, excluded: /Bob Wilson/ },
    { by: 'email', query: 'JOHN@', expected: /John Doe/, excluded: /John Smith/ },
  ])(
    'filters members case-insensitively by $by without false punctuation matches',
    async ({ query, expected, excluded }) => {
      const { screen, searchbox, open } = await renderSelector({})

      await open()
      await searchbox().fill(query)

      await expect.element(screen.getByRole('option', { name: expected })).toBeVisible()
      await expect.element(screen.getByRole('option', { name: excluded })).not.toBeInTheDocument()
      expect(screen.getByRole('option').elements()).toHaveLength(1)
    },
  )

  it('finds a member with an empty name by email', async () => {
    accounts = [...defaultAccounts, createMember(5, { name: '', email: 'noname@example.com' })]
    const { screen, searchbox, open } = await renderSelector({})

    await open()
    await searchbox().fill('NONAME@')

    await expect.element(screen.getByRole('option', { name: /noname@example\.com/ })).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(1)
  })

  it('shows empty state when no member matches and clears the query with the clear control', async () => {
    const { screen, searchbox, open } = await renderSelector({})

    await open()
    const input = searchbox()
    await input.fill('xyz-no-match-xyz')

    await expect.element(screen.getByText('common.noData')).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(0)

    // `SelectClear` is aria-hidden by design, so locate the clear button within the input group.
    const clearButton = input.element().parentElement!.querySelector('button')!
    await userEvent.click(clearButton)

    await expect.element(input).toHaveValue('')
    await expect.element(input).toHaveFocus()
    await expect.element(screen.getByRole('option', { name: /Jane Smith/ })).toBeVisible()
    expect(screen.getByRole('option').elements()).toHaveLength(defaultAccounts.length)
  })

  it('selects a member by click and closes the popup', async () => {
    const { screen, open, onSelect } = await renderSelector({})

    await open()
    await screen.getByRole('option', { name: /Jane Smith/ }).click()

    expect(onSelect).toHaveBeenCalledExactlyOnceWith(JANE_ID)
    await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
  })

  it('opens with Space, filters and navigates with ArrowDown, selects with Enter, and resets query on reopen', async () => {
    const { screen, trigger, searchbox, onSelect } = await renderSelector({})

    await expect.element(trigger).toBeVisible()
    ;(trigger.element() as HTMLElement).focus()
    await userEvent.keyboard(' ')
    await expect.element(screen.getByRole('listbox')).toBeVisible()
    await expect.element(searchbox()).toHaveFocus()

    await userEvent.keyboard('bob')
    await expect.element(screen.getByRole('option', { name: /Bob Wilson/ })).toBeVisible()
    await expect.element(screen.getByRole('option', { name: /Jane Smith/ })).not.toBeInTheDocument()

    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
    expect(onSelect).not.toHaveBeenCalled()

    await userEvent.keyboard(' ')
    await expect.element(searchbox()).toHaveValue('')
    await expect
      .element(screen.getByRole('option', { name: /John Doe/ }))
      .toHaveAttribute('data-highlighted')

    await userEvent.keyboard('{ArrowDown}')
    await expect
      .element(screen.getByRole('option', { name: /Jane Smith/ }))
      .toHaveAttribute('data-highlighted')

    await userEvent.keyboard('{Enter}')
    expect(onSelect).toHaveBeenCalledExactlyOnceWith(JANE_ID)
    await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

  it('closes only the select popup on Escape inside the Transfer Ownership dialog', async () => {
    const onDialogOpenChange = vi.fn()
    const { queryClient } = createConsoleQueryWrapper({
      currentWorkspace: { name: 'Test Workspace', role: 'owner' },
      accountProfile: { id: OWNER_ID, name: 'John Doe', email: 'john@example.com' },
    })

    const screen = await render(
      <QueryClientTestProvider queryClient={queryClient}>
        <Dialog defaultOpen onOpenChange={onDialogOpenChange}>
          <DialogTrigger>Transfer ownership</DialogTrigger>
          <DialogContent>
            <TransferOwnershipContent />
          </DialogContent>
        </Dialog>
      </QueryClientTestProvider>,
    )

    const modalDialog = screen.getByRole('dialog', {
      name: 'workspaceMembers.members.transferModal.title',
    })
    await expect.element(modalDialog).toBeVisible()

    await screen
      .getByRole('button', { name: 'workspaceMembers.members.transferModal.sendVerifyCode' })
      .click()
    await screen
      .getByRole('textbox', { name: 'workspaceMembers.members.transferModal.codeLabel' })
      .fill('123456')
    await screen
      .getByRole('button', { name: 'workspaceMembers.members.transferModal.continue' })
      .click()

    const trigger = screen.getByRole('combobox', {
      name: 'workspaceMembers.members.transferModal.transferLabel',
    })
    await expect.element(trigger).toBeVisible()
    await trigger.click()
    await expect.element(screen.getByRole('listbox')).toBeVisible()

    await userEvent.keyboard('{Escape}')

    await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
    await expect.element(modalDialog).toBeVisible()
    expect(onDialogOpenChange).not.toHaveBeenCalled()
    await expect
      .element(
        screen.getByRole('button', { name: 'workspaceMembers.members.transferModal.transfer' }),
      )
      .toBeDisabled()
  })
})
