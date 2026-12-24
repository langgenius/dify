import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as renderWithoutUrlState } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import RosterPage from '../page'

const researchTagId = '00000000-0000-4000-8000-000000000011'
const financeTagId = '00000000-0000-4000-8000-000000000012'
const listAgents = vi.hoisted(() => vi.fn())
const queryValues = vi.hoisted(() => ({
  agent_type: 'dify',
  created_by_me: false,
  external_status: 'all',
  filter: 'all',
  keyword: '',
  sort_by: 'last_modified',
  tag_ids: '',
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.get': listAgents,
      'tags.get': () => [
        { id: researchTagId, name: 'Research', type: 'agent' },
        { id: financeTagId, name: 'Finance', type: 'agent' },
      ],
    }),
  }
})

vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => path,
}))

const permissions = vi.hoisted(() => ({ canImport: true }))
vi.mock('@/features/agent-v2/permissions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/agent-v2/permissions')>()),
  useCanCreateAgents: () => true,
  useCanImportAgents: () => permissions.canImport,
}))

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    navigation: () => ({ push: vi.fn() }),
  })
})

vi.mock('@/features/app-creation/dsl-dialog', async () => {
  const { Dialog, DialogPopup, DialogPortal } = await import('@langgenius/dify-ui/dialog')
  return {
    default: ({
      handle,
      open,
      droppedFile,
    }: {
      handle?: import('@langgenius/dify-ui/dialog').DialogHandle<{ droppedFile?: File }>
      open?: boolean
      droppedFile?: File
    }) => (
      <Dialog handle={handle} open={open}>
        {({ payload }) => (
          <DialogPortal>
            <DialogPopup aria-label="app.importApp">
              {(payload?.droppedFile ?? droppedFile)?.name}
            </DialogPopup>
          </DialogPortal>
        )}
      </Dialog>
    ),
  }
})

vi.mock('../components/agent-roster-list', () => ({
  AgentRosterList: () => <div>Agent roster</div>,
}))

const onUrlUpdate = vi.fn()
const render = createNuqsTestRenderer(renderWithoutUrlState, () => ({
  hasMemory: true,
  onUrlUpdate,
  searchParams: { ...queryValues, created_by_me: String(queryValues.created_by_me) },
}))

describe('RosterPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    queryValues.agent_type = 'dify'
    queryValues.created_by_me = false
    queryValues.external_status = 'all'
    queryValues.filter = 'all'
    queryValues.keyword = ''
    queryValues.sort_by = 'last_modified'
    queryValues.tag_ids = ''
    permissions.canImport = true
    listAgents.mockReset().mockResolvedValue({
      data: [],
      has_more: false,
      page: 1,
      publication_counts: { drafts: 2, published: 1 },
    })
  })

  it('reconciles the route title with client branding', () => {
    render(<RosterPage />, {
      systemFeatures: {
        branding: {
          enabled: true,
          application_title: 'Acme',
        },
      },
    })

    expect(document.title).toBe('agentRoster.roster.title - Acme')
    expect(screen.getByRole('heading', { name: 'agentRoster.roster.title' })).toBeInTheDocument()
  })

  it('combines tags with the keyword, publication and creator filters and displays server-owned counts', async () => {
    queryValues.filter = 'drafts'
    queryValues.keyword = 'Analyst'
    queryValues.created_by_me = true
    queryValues.tag_ids = `${researchTagId};${financeTagId}`
    render(<RosterPage />)
    expect(
      await screen.findByRole('radio', { name: 'agentRoster.roster.filters.published 1' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 2' }),
    ).toBeInTheDocument()
    expect(listAgents).toHaveBeenCalledWith({
      query: {
        limit: 30,
        page: 1,
        publication_status: 'drafts',
        name: 'Analyst',
        is_created_by_me: true,
        tag_ids: [researchTagId, financeTagId],
        sort_by: 'last_modified',
      },
    })
  })

  it('keeps previous counts while the next filter request is pending, then displays the new response', async () => {
    const user = userEvent.setup()
    const nextPage = createDeferred<unknown>()
    listAgents
      .mockResolvedValueOnce({
        data: [],
        has_more: false,
        page: 1,
        publication_counts: { drafts: 2, published: 1 },
      })
      .mockReturnValueOnce(nextPage.promise)
    render(<RosterPage />)
    expect(
      await screen.findByRole('radio', { name: 'agentRoster.roster.filters.published 1' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 2' }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 2' }))
    await waitFor(() => expect(listAgents).toHaveBeenCalledTimes(2))
    expect(
      screen.getByRole('radio', { name: 'agentRoster.roster.filters.published 1' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 2' })).toBeChecked()
    await act(async () =>
      nextPage.resolve({
        data: [],
        has_more: false,
        page: 1,
        publication_counts: { drafts: 4, published: 1 },
      }),
    )
    expect(
      await screen.findByRole('radio', { name: 'agentRoster.roster.filters.drafts 4' }),
    ).toBeChecked()
  })

  it('renders stable zero counts before the first server response', () => {
    listAgents.mockReturnValue(new Promise(() => {}))

    render(<RosterPage />)

    expect(
      screen.getByRole('radio', { name: 'agentRoster.roster.filters.published 0' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 0' }),
    ).toBeInTheDocument()
  })

  describe('importing a DSL file on the Dify roster', () => {
    const dsl = () =>
      new File(['version: 0.1.0\nkind: app\napp:\n  mode: agent'], 'researcher.yml', {
        type: 'application/yaml',
      })
    const dataTransfer = (files: File[]) => ({ dataTransfer: { files, types: ['Files'] } })

    it('opens the import dialog with the file dropped on the roster', async () => {
      render(<RosterPage />)
      expect(screen.queryByRole('dialog', { name: 'app.importApp' })).not.toBeInTheDocument()

      fireEvent.drop(screen.getByText('Agent roster'), dataTransfer([dsl()]))

      expect(await screen.findByRole('dialog', { name: 'app.importApp' })).toHaveTextContent(
        'researcher.yml',
      )
    })

    it('opens the same import dialog from the create menu', async () => {
      const user = userEvent.setup()
      render(<RosterPage />)

      await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
      await user.click(screen.getByRole('menuitem', { name: /app\.importApp/ }))

      expect(await screen.findByRole('dialog', { name: 'app.importApp' })).toBeEmptyDOMElement()
    })

    it('offers neither the drop nor the menu item without import permission', async () => {
      const user = userEvent.setup()
      permissions.canImport = false
      render(<RosterPage />)
      const roster = screen.getByText('Agent roster')

      fireEvent.dragEnter(roster, dataTransfer([dsl()]))
      expect(roster.closest('[data-dragging]')).toBeNull()
      fireEvent.drop(roster, dataTransfer([dsl()]))
      expect(screen.queryByRole('dialog', { name: 'app.importApp' })).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
      expect(
        screen.getByRole('menuitem', { name: 'app.newApp.startFromBlank' }),
      ).toBeInTheDocument()
      expect(screen.queryByRole('menuitem', { name: /app\.importApp/ })).not.toBeInTheDocument()
    })
  })
})
