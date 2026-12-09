import type { AccessControlSubjects } from '../specific-groups-or-members'
import type { AccessControlAccount, AccessControlGroup, Subject } from '@/models/access-control'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { AccessMode, SubjectType } from '@/models/access-control'
import { renderWithAccountProfile as render } from '@/test/console/account-profile'
import { createDeferred } from '@/test/deferred'
import AccessControlItem from '../access-control-item'
import AddMemberOrGroupDialog from '../add-member-or-group-pop'

const { mockSearch } = vi.hoisted(() => ({ mockSearch: vi.fn() }))
const originalIntersectionObserver = globalThis.IntersectionObserver
const intersectionObserverMocks = vi.hoisted(() => ({
  callback: null as null | ((entries: Array<{ isIntersecting: boolean }>) => void),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'enterprise.webAppAuth.searchForWhilteListCandidates': (input) => mockSearch(input),
    }),
  }
})

const createGroup = (overrides: Partial<AccessControlGroup> = {}): AccessControlGroup => ({
  id: 'group-1',
  name: 'Group One',
  groupSize: 5,
  ...overrides,
})

const createMember = (overrides: Partial<AccessControlAccount> = {}): AccessControlAccount => ({
  id: 'member-1',
  name: 'Member One',
  email: 'member@example.com',
  avatar: '',
  ...overrides,
})

function ControlledDialog({
  onChange = () => {},
}: {
  onChange?: (value: AccessControlSubjects) => void
}) {
  const [subjects, setSubjects] = useState<AccessControlSubjects>({ groups: [], members: [] })

  const handleChange = (nextSubjects: AccessControlSubjects) => {
    setSubjects(nextSubjects)
    onChange(nextSubjects)
  }

  return <AddMemberOrGroupDialog subjects={subjects} onChange={handleChange} />
}

function DialogInsideAccessOption() {
  return (
    <RadioGroup
      aria-label="Access"
      value={AccessMode.SPECIFIC_GROUPS_MEMBERS}
      onValueChange={() => {}}
    >
      <AccessControlItem type={AccessMode.SPECIFIC_GROUPS_MEMBERS}>
        <ControlledDialog />
      </AccessControlItem>
    </RadioGroup>
  )
}

describe('AddMemberOrGroupDialog', () => {
  const baseGroup = createGroup()
  const baseMember = createMember()
  const groupSubject: Subject = {
    subjectId: baseGroup.id,
    subjectType: SubjectType.GROUP,
    groupData: baseGroup,
  }
  const memberSubject: Subject = {
    subjectId: baseMember.id,
    subjectType: SubjectType.ACCOUNT,
    accountData: baseMember,
  }

  beforeAll(() => {
    class MockIntersectionObserver {
      constructor(callback: (entries: Array<{ isIntersecting: boolean }>) => void) {
        intersectionObserverMocks.callback = callback
      }

      observe = vi.fn(() => undefined)
      disconnect = vi.fn(() => undefined)
      unobserve = vi.fn(() => undefined)
    }

    // @ts-expect-error test DOM typings do not guarantee IntersectionObserver here
    globalThis.IntersectionObserver = MockIntersectionObserver
  })

  beforeEach(() => {
    vi.clearAllMocks()
    mockSearch.mockResolvedValue({
      currPage: 1,
      subjects: [groupSubject, memberSubject],
      hasMore: false,
    })
  })

  afterAll(() => {
    globalThis.IntersectionObserver = originalIntersectionObserver
  })

  it('should open the search popover and display candidates', async () => {
    const user = userEvent.setup()
    render(<ControlledDialog />)

    await user.click(screen.getByText('common.operation.add'))

    const searchLabel = 'app.accessControlDialog.operateGroupAndMember.searchPlaceholder'
    expect(screen.getByRole('dialog', { name: searchLabel })).toBeInTheDocument()
    expect(screen.getByRole('searchbox', { name: searchLabel })).toHaveFocus()
    expect(await screen.findByText(baseGroup.name)).toBeInTheDocument()
    expect(screen.getByText(baseMember.name)).toBeInTheDocument()
  })

  it('should list only candidates with a usable identity', async () => {
    mockSearch.mockResolvedValue({
      currPage: 1,
      subjects: [
        groupSubject,
        { subjectId: 'group-2', subjectType: SubjectType.GROUP, groupData: { id: 'group-2' } },
        {
          subjectId: 'member-2',
          subjectType: SubjectType.ACCOUNT,
          accountData: { id: 'member-2', name: 'No Email Member' },
        },
        { subjectType: SubjectType.ACCOUNT, accountData: { ...baseMember, name: 'No Subject Id' } },
        {
          subjectId: 'robot-1',
          subjectType: 'robot',
          accountData: { ...baseMember, name: 'Robot' },
        },
        memberSubject,
      ],
      hasMore: false,
    })
    const user = userEvent.setup()
    render(<ControlledDialog />)

    await user.click(screen.getByText('common.operation.add'))

    expect(await screen.findByText(baseGroup.name)).toBeInTheDocument()
    expect(screen.getByText(baseMember.name)).toBeInTheDocument()
    expect(screen.queryByText('No Email Member')).not.toBeInTheDocument()
    expect(screen.queryByText('No Subject Id')).not.toBeInTheDocument()
    expect(screen.queryByText('Robot')).not.toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /Group One|Member One/ })).toHaveLength(2)
  })

  it('should keep group selection and expansion as separate keyboard actions', async () => {
    const user = userEvent.setup()
    render(<ControlledDialog />)

    await user.click(screen.getByText('common.operation.add'))

    const groupToggle = await screen.findByRole('button', { name: /Group One/ })
    const expandButton = screen.getByRole('button', {
      name: 'app.accessControlDialog.operateGroupAndMember.expand',
    })

    groupToggle.focus()
    await user.tab()

    expect(expandButton).toHaveFocus()
  })

  it('should allow expanding groups and report selected members', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<ControlledDialog onChange={onChange} />)

    await user.click(screen.getByText('common.operation.add'))
    await user.click(
      await screen.findByText('app.accessControlDialog.operateGroupAndMember.expand'),
    )

    await waitFor(() =>
      expect(mockSearch).toHaveBeenLastCalledWith({
        query: expect.objectContaining({ groupId: baseGroup.id }),
      }),
    )

    const memberToggle = await screen.findByRole('button', { name: /Member One/ })

    expect(memberToggle).toHaveAttribute('aria-pressed', 'false')
    await user.click(memberToggle)
    expect(onChange).toHaveBeenCalledWith({ groups: [], members: [baseMember] })
    expect(memberToggle).toHaveAttribute('aria-pressed', 'true')
  })

  it('should stay open when expanding a group inside an access option', async () => {
    const user = userEvent.setup()
    render(<DialogInsideAccessOption />)

    const addButton = screen.getByRole('button', { name: 'common.operation.add' })
    await user.click(addButton)
    await user.click(
      await screen.findByRole('button', {
        name: 'app.accessControlDialog.operateGroupAndMember.expand',
      }),
    )

    expect(addButton).toHaveAttribute('aria-expanded', 'true')
    await waitFor(() =>
      expect(mockSearch).toHaveBeenLastCalledWith({
        query: expect.objectContaining({ groupId: baseGroup.id }),
      }),
    )
  })

  it('keeps member-search loading text in its existing live region', async () => {
    const search = createDeferred<{ currPage: number; subjects: Subject[]; hasMore: boolean }>()
    mockSearch.mockReturnValue(search.promise)
    const user = userEvent.setup()
    render(<ControlledDialog />)
    await user.click(screen.getByText('common.operation.add'))
    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('common.loading')
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()

    await act(async () => search.resolve({ currPage: 1, subjects: [], hasMore: false }))
    await waitFor(() =>
      expect(status).toHaveTextContent('app.accessControlDialog.operateGroupAndMember.noResult'),
    )
    expect(screen.getByRole('status')).toBe(status)
  })

  it('should keep breadcrumbs visible when the current group has no candidates', async () => {
    mockSearch.mockImplementation(async ({ query }: { query: { groupId?: string } }) => ({
      currPage: 1,
      subjects: query.groupId ? [] : [groupSubject, memberSubject],
      hasMore: false,
    }))

    const user = userEvent.setup()
    render(<ControlledDialog />)
    await user.click(screen.getByText('common.operation.add'))
    await user.click(
      await screen.findByText('app.accessControlDialog.operateGroupAndMember.expand'),
    )

    const allMembersButton = await screen.findByRole('button', {
      name: 'app.accessControlDialog.operateGroupAndMember.allMembers',
    })
    expect(allMembersButton).toBeInTheDocument()
    const path = within(
      screen.getByRole('navigation', {
        name: 'app.accessControlDialog.operateGroupAndMember.allMembers',
      }),
    )
    expect(path.getAllByRole('listitem')).toHaveLength(2)
    expect(path.getByText(baseGroup.name)).toHaveAttribute('aria-current', 'location')
    expect(await screen.findByRole('status')).toHaveTextContent(
      'app.accessControlDialog.operateGroupAndMember.noResult',
    )

    await user.click(allMembersButton)
    await waitFor(() =>
      expect(mockSearch).toHaveBeenLastCalledWith({
        query: expect.objectContaining({ groupId: undefined }),
      }),
    )
  })
})
