import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import {
  formatAgentFaceIcon,
  getAgentFaces,
  parseAgentFaceIcon,
} from '@/app/components/base/agent-faces/faces'
import {
  formatFaceSurfaceBackground,
  resolveFaceSurface,
} from '@/app/components/base/agent-faces/palette'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import { AgentScope } from '@/features/agent-v2/analytics'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { CreateAgentDialog } from '../create-agent-dialog'

const navigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const mutateRequest = vi.hoisted(() => vi.fn())

const toastMock = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
}))

const trackCreateAppMock = vi.hoisted(() => vi.fn())

vi.mock('@/app/notifications', () => ({
  toast: toastMock,
}))

vi.mock('@/utils/create-app-tracking', () => ({
  trackCreateApp: trackCreateAppMock,
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.post': mutateRequest,
    }),
  }
})

function Owner({ onOpenChange }: { onOpenChange?: (open: boolean) => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Create agent
      </button>
      <CreateAgentDialog
        open={open}
        onOpenChange={(nextOpen) => {
          onOpenChange?.(nextOpen)
          setOpen(nextOpen)
        }}
      />
    </>
  )
}

describe('CreateAgentDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mutateRequest.mockReset().mockResolvedValue({
      id: 'agent-1',
      binding: { agent_id: 'roster-agent-1', binding_type: 'roster_agent' },
    })
  })

  it('creates an agent with trimmed fields and default icon, then opens its configure page', async () => {
    const user = userEvent.setup()
    render(<Owner />)

    await user.click(screen.getByRole('button', { name: 'Create agent' }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    await user.type(
      within(dialog).getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
      ' Research Agent ',
    )
    await user.type(
      within(dialog).getByRole('textbox', { name: /agentRoster\.roster\.createForm\.roleLabel/ }),
      ' Research Assistant ',
    )
    await user.type(
      within(dialog).getByPlaceholderText('agentRoster.roster.createForm.descriptionPlaceholder'),
      ' Find and summarize market materials. ',
    )
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.create' }))

    await waitFor(() => expect(mutateRequest).toHaveBeenCalledOnce())
    const submittedBody = mutateRequest.mock.calls[0]?.[0]?.body as Record<string, unknown>
    expect(submittedBody).toMatchObject({
      name: 'Research Agent',
      description: 'Find and summarize market materials.',
      role: 'Research Assistant',
      icon_type: 'emoji',
    })
    const parsedIcon = parseAgentFaceIcon(String(submittedBody.icon))
    expect(parsedIcon).toBeDefined()
    expect(formatAgentFaceIcon(parsedIcon!.face.id, parsedIcon!.palette?.id)).toBe(
      submittedBody.icon,
    )
    const background = String(submittedBody.icon_background)
    const surface = resolveFaceSurface(background)
    expect(surface).toBeDefined()
    expect(formatFaceSurfaceBackground(surface!.id)).toBe(background)
    expect(background).toMatch(/^#[0-9A-F]{6}$/)

    await waitFor(() =>
      expect(navigation.router.push).toHaveBeenCalledWith('/agents/agent-1/configure'),
    )
    expect(trackCreateAppMock).toHaveBeenCalledWith({
      source: 'studio_blank',
      appMode: 'agent-v2',
      agentScope: AgentScope.Global,
    })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(toastMock.success).not.toHaveBeenCalled()
  })

  it('gives a new agent a face that no loaded agent uses', async () => {
    const user = userEvent.setup()
    const random = vi.spyOn(Math, 'random').mockReturnValue(0)
    onTestFinished(() => random.mockRestore())
    const queryClient = createConsoleQueryClient()
    queryClient.setQueryData(consoleQuery.agent.get.key({ type: 'infinite' }), {
      pageParams: [1],
      pages: [{ data: [{ icon: 'face:f000', icon_background: '#F37200' }] }],
    })
    render(<Owner />, { queryClient })

    await user.click(screen.getByRole('button', { name: 'Create agent' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    await user.type(
      within(dialog).getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
      'Research Agent',
    )
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.create' }))

    await waitFor(() => expect(mutateRequest).toHaveBeenCalledOnce())
    expect(mutateRequest.mock.calls[0]?.[0]?.body).toMatchObject({
      icon: formatAgentFaceIcon('f001', 'yellow'),
      icon_background: '#F4F1EA',
    })
  })

  it('shuffles a new agent to another face that no loaded agent uses', async () => {
    const user = userEvent.setup()
    const random = vi.spyOn(Math, 'random').mockReturnValue(0)
    onTestFinished(() => random.mockRestore())
    const [, first, ...others] = getAgentFaces()
    const [taken, free] = others.filter((face) => face.attrs.eyes !== first!.attrs.eyes)
    const queryClient = createConsoleQueryClient()
    queryClient.setQueryData(consoleQuery.agent.get.key({ type: 'infinite' }), {
      pageParams: [1],
      pages: [{ data: [{ icon: 'face:f000' }, { icon: `face:${taken!.id}` }] }],
    })
    queryClient.setQueryData(emojiCatalogOptions.queryKey, [])
    render(<Owner />, { queryClient })

    await user.click(screen.getByRole('button', { name: 'Create agent' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    await user.type(
      within(dialog).getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
      'Research Agent',
    )
    await user.click(
      within(dialog).getByRole('button', { name: 'agentRoster.roster.createForm.changeIcon' }),
    )
    expect(await screen.findByRole('tab', { name: 'app.iconPicker.faces' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await user.click(screen.getByRole('button', { name: 'app.iconPicker.tryYourLuck' }))
    await user.click(screen.getByRole('button', { name: 'app.iconPicker.ok' }))
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.create' }))

    await waitFor(() => expect(mutateRequest).toHaveBeenCalledOnce())
    const submitted = mutateRequest.mock.calls[0]?.[0]?.body as Record<string, unknown>
    expect(parseAgentFaceIcon(String(submitted.icon))?.face.id).toBe(free!.id)
    expect(String(submitted.icon_background)).toMatch(/^#[0-9A-F]{6}$/)
  })

  // spec: agent-v2-lifecycle/save-a-roster-agent-at-the-identity-limits
  it('limits a pasted role to 255 characters when creating an agent', async () => {
    const user = userEvent.setup()
    render(<Owner />)
    await user.click(screen.getByRole('button', { name: 'Create agent' }))
    const dialog = within(
      await screen.findByRole('dialog', {
        name: 'agentRoster.roster.createDialog.title',
      }),
    )
    await user.type(
      dialog.getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
      'Iris',
    )
    const role = dialog.getByRole('textbox', { name: /agentRoster\.roster\.createForm\.roleLabel/ })
    await user.click(role)
    await user.paste('研'.repeat(256))
    expect(role).toHaveValue('研'.repeat(255))
    await user.click(dialog.getByRole('button', { name: 'common.operation.create' }))
    await waitFor(() => expect(mutateRequest).toHaveBeenCalledOnce())
    expect(mutateRequest.mock.calls[0]?.[0]?.body.role).toBe('研'.repeat(255))
  })

  it('shows a field error when creating with an empty name', async () => {
    const user = userEvent.setup()
    render(<Owner />)

    await user.click(screen.getByRole('button', { name: 'Create agent' }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    await user.type(
      within(dialog).getByRole('textbox', { name: /agentRoster\.roster\.createForm\.roleLabel/ }),
      'Research Assistant',
    )
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.create' }))

    expect(
      await within(dialog).findByText('agentRoster.roster.createForm.nameRequired'),
    ).toBeInTheDocument()
    expect(toastMock.error).not.toHaveBeenCalled()
    expect(mutateRequest).not.toHaveBeenCalled()
  })

  it('focuses the name field when opened and resets native form values after closing', async () => {
    const user = userEvent.setup()
    render(<Owner />)

    const trigger = screen.getByRole('button', { name: 'Create agent' })
    await user.click(trigger)

    let dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    const nameInput = within(dialog).getByRole('textbox', {
      name: 'agentRoster.roster.createForm.nameLabel',
    })
    const descriptionInput = within(dialog).getByRole('textbox', {
      name: /agentRoster\.roster\.createForm\.descriptionLabel/,
    })
    expect(nameInput).toHaveFocus()

    await user.type(nameInput, 'Temporary Agent')
    await user.type(descriptionInput, 'Temporary description')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => {
      expect(
        screen.queryByRole('dialog', { name: 'agentRoster.roster.createDialog.title' }),
      ).not.toBeInTheDocument()
    })

    await user.click(trigger)
    dialog = await screen.findByRole('dialog', { name: 'agentRoster.roster.createDialog.title' })
    expect(
      within(dialog).getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
    ).toHaveValue('')
    expect(
      within(dialog).getByRole('textbox', {
        name: /agentRoster\.roster\.createForm\.descriptionLabel/,
      }),
    ).toHaveValue('')
  })

  it('allows creation without optional role and description', async () => {
    const user = userEvent.setup()
    render(<Owner />)

    await user.click(screen.getByRole('button', { name: 'Create agent' }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    await user.type(
      within(dialog).getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
      'Research Agent',
    )
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.create' }))

    await waitFor(() => expect(mutateRequest).toHaveBeenCalledOnce())
    const submittedBody = mutateRequest.mock.calls[0]?.[0]?.body as Record<string, unknown>
    expect(submittedBody).toMatchObject({
      name: 'Research Agent',
      description: '',
      role: '',
      icon_type: 'emoji',
    })
    const parsedIcon = parseAgentFaceIcon(String(submittedBody.icon))
    expect(parsedIcon).toBeDefined()
    expect(formatAgentFaceIcon(parsedIcon!.face.id, parsedIcon!.palette?.id)).toBe(
      submittedBody.icon,
    )
    const background = String(submittedBody.icon_background)
    const surface = resolveFaceSurface(background)
    expect(surface).toBeDefined()
    expect(formatFaceSurfaceBackground(surface!.id)).toBe(background)
    expect(background).toMatch(/^#[0-9A-F]{6}$/)
  })

  it('stays open while the agent is being created', async () => {
    const user = userEvent.setup()
    mutateRequest.mockReturnValue(new Promise(() => {}))
    const onOpenChange = vi.fn()
    render(<Owner onOpenChange={onOpenChange} />)

    await user.click(screen.getByRole('button', { name: 'Create agent' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.createDialog.title',
    })
    await user.type(
      within(dialog).getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' }),
      'Research Agent',
    )
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.create' }))
    await waitFor(() => expect(mutateRequest).toHaveBeenCalledOnce())

    await user.keyboard('{Escape}')
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(
      screen.getByRole('dialog', { name: 'agentRoster.roster.createDialog.title' }),
    ).toBeInTheDocument()
  })

  it('closes on Escape when no creation is pending', async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()
    render(<Owner onOpenChange={onOpenChange} />)

    await user.click(screen.getByRole('button', { name: 'Create agent' }))
    await screen.findByRole('dialog', { name: 'agentRoster.roster.createDialog.title' })
    await user.keyboard('{Escape}')
    expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false)
  })
})
