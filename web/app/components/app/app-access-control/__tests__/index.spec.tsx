import type { ReactElement } from 'react'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { AccessMode } from '@/models/access-control'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import AccessControl from '../index'

let mockWebappAuth = {
  enabled: true,
  allow_sso: true,
  allow_email_password_login: false,
  allow_email_code_login: false,
  allow_public_access: true,
}

const render = (ui: ReactElement) =>
  renderWithConsoleQuery(ui, {
    systemFeatures: { webapp_auth: mockWebappAuth },
  })

const { mockMutateAsync, mockGetSubjects } = vi.hoisted(() => ({
  mockMutateAsync: vi.fn(),
  mockGetSubjects: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'enterprise.webAppAuth.updateWebAppWhitelistSubjects': (input) => mockMutateAsync(input),
      'enterprise.webAppAuth.getWebAppWhitelistSubjects': (input) => mockGetSubjects(input),
      'enterprise.webAppAuth.searchForWhilteListCandidates': () => ({ subjects: [] }),
    }),
  }
})

describe('AccessControl', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockWebappAuth = {
      enabled: true,
      allow_sso: true,
      allow_email_password_login: false,
      allow_email_code_login: false,
      allow_public_access: true,
    }
    mockMutateAsync.mockResolvedValue(undefined)
    mockGetSubjects.mockResolvedValue({ groups: [], members: [] })
  })

  it('should initialize the mode from the app and update it on confirm', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    const toastSpy = vi.spyOn(toast, 'success').mockReturnValue('toast-success')
    const app = createAppDetailFixture({
      id: 'app-id-1',
      access_mode: AccessMode.PUBLIC,
    })

    render(<AccessControl app={app} onClose={vi.fn()} onConfirm={onConfirm} />)
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() => {
      expect(mockMutateAsync.mock.calls[0]?.[0]).toEqual({
        body: {
          appId: app.id,
          accessMode: AccessMode.PUBLIC,
        },
      })
      expect(toastSpy).toHaveBeenCalledWith('app.accessControlDialog.updateSuccess')
      expect(onConfirm).toHaveBeenCalledTimes(1)
    })
  })

  it('should submit the successfully loaded specific subjects', async () => {
    const user = userEvent.setup()
    mockGetSubjects.mockResolvedValue({
      groups: [
        { id: 'group-1', name: 'Group', groupSize: 2 },
        { id: 'group-without-name', groupSize: 1 },
      ],
      members: [
        { id: 'member-1', name: 'Member', email: 'member@example.com' },
        { id: 'member-without-email', name: 'No Email' },
      ],
    })

    render(
      <AccessControl
        app={{ id: 'app-id-2', access_mode: AccessMode.SPECIFIC_GROUPS_MEMBERS }}
        onClose={vi.fn()}
      />,
    )
    expect(mockGetSubjects).toHaveBeenCalledWith({ query: { appId: 'app-id-2' } })
    await user.click(await screen.findByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() => {
      expect(mockMutateAsync.mock.calls[0]?.[0]).toEqual({
        body: {
          appId: 'app-id-2',
          accessMode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
          subjects: [
            { subjectId: 'group-1', subjectType: 'group' },
            { subjectId: 'member-1', subjectType: 'account' },
          ],
        },
      })
    })
  })

  it('should disable confirmation and preserve the error when specific subjects fail to load', async () => {
    const user = userEvent.setup()
    mockGetSubjects.mockRejectedValue(new Error('subjects failed'))

    render(
      <AccessControl
        app={{ id: 'app-id-3', access_mode: AccessMode.SPECIFIC_GROUPS_MEMBERS }}
        onClose={vi.fn()}
      />,
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('common.dynamicSelect.error')
    expect(screen.queryByText('app.accessControlDialog.noGroupsOrMembers')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'common.operation.confirm' })).toBeDisabled()
    expect(mockMutateAsync).not.toHaveBeenCalled()

    expect(mockGetSubjects).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    await waitFor(() => expect(mockGetSubjects).toHaveBeenCalledTimes(2))
  })

  it('should show the external-members option when the SSO tip is visible', () => {
    mockWebappAuth = {
      enabled: false,
      allow_sso: false,
      allow_email_password_login: false,
      allow_email_code_login: false,
      allow_public_access: true,
    }

    render(
      <AccessControl
        app={createAppDetailFixture({ id: 'app-id-4', access_mode: AccessMode.PUBLIC })}
        onClose={vi.fn()}
      />,
    )

    expect(screen.getByText('app.accessControlDialog.accessItems.external')).toBeInTheDocument()
    expect(screen.getByText('app.accessControlDialog.accessItems.anyone')).toBeInTheDocument()
  })

  it('should preserve an unfinished selection when the parent rerenders', async () => {
    const user = userEvent.setup()
    const app = createAppDetailFixture({ id: 'app-id-5', access_mode: AccessMode.PUBLIC })
    const { rerender } = render(<AccessControl app={app} onClose={vi.fn()} />)

    const organization = screen.getByRole('radio', {
      name: 'app.accessControlDialog.accessItems.organization',
    })
    await user.click(organization)
    expect(organization).toBeChecked()

    rerender(<AccessControl app={{ ...app }} onClose={vi.fn()} />)
    expect(organization).toBeChecked()
  })

  it('should disable public access and explain why when it is disabled by the system', () => {
    mockWebappAuth = {
      enabled: true,
      allow_sso: true,
      allow_email_password_login: false,
      allow_email_code_login: false,
      allow_public_access: false,
    }

    render(
      <AccessControl
        app={createAppDetailFixture({
          id: 'app-id-6',
          access_mode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
        })}
        onClose={vi.fn()}
      />,
    )

    const publicOption = screen.getByRole('radio', {
      name: /app\.accessControlDialog\.accessItems\.anyone/,
    })
    expect(publicOption).toHaveAttribute('aria-disabled', 'true')
    expect(
      screen.getByRole('button', { name: 'app.accessControlDialog.accessItems.anyone' }),
    ).toBeInTheDocument()
  })
})
