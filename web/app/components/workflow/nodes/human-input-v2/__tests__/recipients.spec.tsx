import type { HumanInputV2Recipient } from '../types'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { createHttpError } from '@/service/http-error'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import Recipients from '../components/recipients'
import {
  contact,
  contactApi,
  organizationContact,
  renderContactOwner,
  resetContactApi,
} from './fixtures/contact-api'

vi.mock('@/service/console', async () => ({
  consoleQuery: (await import('./fixtures/contact-api')).testConsoleQuery,
}))
vi.mock('@/app/components/workflow/nodes/_base/components/variable/var-reference-picker', () => ({
  default: ({
    trigger,
    onChange,
  }: {
    trigger: React.ReactElement
    onChange: (value: string[]) => void
  }) => (
    <Popover>
      <PopoverTrigger render={trigger} />
      <PopoverContent>
        <button type="button" onClick={() => onChange(['start', 'owner_email'])}>
          Requester email
        </button>
      </PopoverContent>
    </Popover>
  ),
}))

const Harness = ({
  initial = [],
  readonly = false,
  isTriggerMode = false,
  observe = () => {},
}: {
  initial?: HumanInputV2Recipient[]
  readonly?: boolean
  isTriggerMode?: boolean
  observe?: (value: HumanInputV2Recipient[]) => void
}) => {
  const [value, setValue] = useState(initial)
  return (
    <Recipients
      nodeId="hitl"
      readonly={readonly}
      isTriggerMode={isTriggerMode}
      value={value}
      onChange={(next) => {
        setValue(next)
        observe(next)
      }}
    />
  )
}
const openPicker = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(
    await screen.findByRole('button', {
      name: 'workflow.nodes.humanInputV2.recipients.addContact',
    }),
  )
  return screen.findByRole('listbox')
}
const field = () => screen.getByRole('combobox')
const initiatorLabel = 'workflow.nodes.humanInputV2.recipients.type.initiator'
const initiatorUnavailableMessage =
  'workflow.nodes.humanInputV2.recipients.initiatorUnavailableInTriggerWorkflow'
beforeEach(resetContactApi)

describe('recipient selection through generated queries', () => {
  it('uses batch channel metadata after selecting a contact from search', async () => {
    contactApi.batch.mockResolvedValue({ data: [{ ...contact, im_providers: ['feishu'] }] })
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />, 'editor')
    await openPicker(user)
    await user.click(await screen.findByRole('option', { name: /^Evan Zhang/ }))
    await user.click(
      await screen.findByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ }),
    )
    const dialog = await screen.findByRole('dialog', { name: contact.name })
    expect(await within(dialog).findByRole('img', { name: 'Feishu' })).toBeVisible()
    expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
    expect(contactApi.contacts).not.toHaveBeenCalled()
  })

  it('restores selected contact channels through the editor-safe batch when details and the node reopen', async () => {
    contactApi.batch.mockResolvedValue({ data: [{ ...contact, im_providers: ['feishu'] }] })
    const user = userEvent.setup()
    const observe = vi.fn()
    const selected: HumanInputV2Recipient[] = [{ type: 'contact', contact_id: contact.id }]
    const first = renderContactOwner(<Harness initial={selected} observe={observe} />, 'editor')
    const info = await screen.findByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ })
    await user.click(info)
    let dialog = await screen.findByRole('dialog', { name: contact.name })
    expect(within(dialog).getByRole('img', { name: 'Feishu' })).toBeVisible()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(info)
    dialog = await screen.findByRole('dialog', { name: contact.name })
    expect(within(dialog).getByRole('img', { name: 'Feishu' })).toBeVisible()
    first.unmount()
    first.client.clear()

    renderContactOwner(<Harness initial={selected} observe={observe} />, 'editor')
    await user.click(
      await screen.findByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ }),
    )
    dialog = await screen.findByRole('dialog', { name: contact.name })
    expect(within(dialog).getByRole('img', { name: 'Feishu' })).toBeVisible()
    expect(contactApi.batch).toHaveBeenCalledTimes(2)
    expect(contactApi.options).not.toHaveBeenCalled()
    expect(contactApi.contacts).not.toHaveBeenCalled()
    expect(observe).not.toHaveBeenCalled()
  })

  it('adds a contact from the picker and removes the selected chip', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await openPicker(user)
    await screen.findByRole('option', { name: /^Evan Zhang/ })
    await user.click(screen.getByRole('option', { name: /^Evan Zhang/ }))
    expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
    await user.click(await screen.findByRole('button', { name: /recipients.remove.*Evan Zhang/ }))
    expect(observe).toHaveBeenLastCalledWith([])
    expect(field()).toHaveFocus()
  })

  it('prevents adding Initiator with the pointer or Enter in a trigger workflow', async () => {
    contactApi.options.mockResolvedValue({ data: [], total: 0, page: 1, limit: 20 })
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness isTriggerMode observe={observe} />)
    await openPicker(user)

    const initiator = await screen.findByRole('option', { name: initiatorLabel })
    expect(initiator).toHaveAttribute('aria-disabled', 'true')
    expect(initiator).toHaveAccessibleDescription(initiatorUnavailableMessage)
    expect(within(initiator).getByText(initiatorUnavailableMessage)).toBeVisible()
    await user.click(initiator)
    expect(observe).not.toHaveBeenCalled()

    await user.type(field(), 'initiator')
    await screen.findByText(/recipients\.resultCount/)
    await user.keyboard('{Enter}')
    expect(observe).not.toHaveBeenCalled()
  })

  it('keeps Initiator selectable with Enter in a manual workflow', async () => {
    contactApi.options.mockResolvedValue({ data: [], total: 0, page: 1, limit: 20 })
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)

    await user.type(await screen.findByRole('combobox'), 'initiator')
    const initiator = await screen.findByRole('option', { name: initiatorLabel })
    expect(initiator).not.toHaveAttribute('aria-disabled', 'true')
    await screen.findByText(/recipients\.resultCount/)
    await user.keyboard('{Enter}')
    expect(observe).toHaveBeenLastCalledWith([{ type: 'initiator' }])
  })

  it('keeps an existing Initiator visible and removable in a trigger workflow', async () => {
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(
      <Harness initial={[{ type: 'initiator' }]} isTriggerMode observe={observe} />,
    )

    const initiator = screen.getByLabelText(initiatorLabel)
    expect(initiator).toHaveAttribute('aria-invalid', 'true')
    expect(initiator).toHaveAccessibleDescription(initiatorUnavailableMessage)
    expect(screen.getByText(initiatorUnavailableMessage)).toBeVisible()
    expect(observe).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /recipients.remove.*initiator/ }))
    expect(observe).toHaveBeenLastCalledWith([])
    expect(screen.queryByText(initiatorUnavailableMessage)).not.toBeInTheDocument()
  })

  it.each([true, false])(
    'gates the platform source on authoritative features (%s)',
    async (enabled) => {
      contactApi.features.mockResolvedValue(
        createFeaturesFixture({ im_centrally_managed: enabled }),
      )
      const user = userEvent.setup()
      renderContactOwner(<Harness />)
      await openPicker(user)
      await screen.findByRole('radio', {
        name: 'workflow.nodes.humanInputV2.recipients.contactSource.workspace',
      })
      await waitFor(() => expect(contactApi.features).toHaveBeenCalled())
      expect(screen.queryByRole('radio', { name: 'contacts.type.platform' }) !== null).toBe(enabled)
    },
  )

  it('does not fetch unbounded pages when a source has no matches in the current page', async () => {
    contactApi.options.mockImplementation(async ({ query }) => ({
      data: query.page === 1 ? [{ ...contact, type: 'external' as const }] : [contact],
      total: 40,
      page: query.page ?? 1,
      limit: 20,
    }))
    const user = userEvent.setup()
    renderContactOwner(<Harness />)
    await openPicker(user)
    await screen.findByRole('option', { name: /^Evan Zhang/ })
    await user.click(
      screen.getByRole('radio', {
        name: 'workflow.nodes.humanInputV2.recipients.contactSource.workspace',
      }),
    )
    expect(contactApi.options).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole('option', { name: 'workflow.common.loadMore' }))
    expect(await screen.findByRole('option', { name: /^Evan Zhang/ })).toBeVisible()
    expect(
      screen.queryByRole('option', { name: 'workflow.common.loadMore' }),
    ).not.toBeInTheDocument()
    expect(contactApi.options).toHaveBeenCalledTimes(2)
  })

  it('searches remotely without reusing stale results for a new query', async () => {
    const user = userEvent.setup()
    contactApi.options.mockImplementation(async ({ query }) => ({
      data: query.keyword?.includes('amanda') ? [organizationContact] : [contact],
      total: 1,
      page: 1,
      limit: 20,
    }))
    renderContactOwner(<Harness />)
    await user.type(await screen.findByRole('combobox'), 'amanda')
    expect(await screen.findByRole('option', { name: /^Amanda Lin/ })).toBeVisible()
    expect(screen.queryByRole('option', { name: /^Evan Zhang/ })).not.toBeInTheDocument()
    expect(
      contactApi.options.mock.calls.every(
        ([input]) => !input.query.keyword || input.query.keyword === 'amanda',
      ),
    ).toBe(true)
  })

  it('keeps the picker recoverable after a failed search', async () => {
    const user = userEvent.setup()
    contactApi.options.mockRejectedValueOnce(new Error('unavailable'))
    renderContactOwner(<Harness />)
    await openPicker(user)
    await user.click(await screen.findByRole('option', { name: 'common.operation.retry' }))
    expect(await screen.findByRole('option', { name: /^Evan Zhang/ })).toBeVisible()
  })

  it('shows the load failure over a generic server message', async () => {
    const user = userEvent.setup()
    contactApi.options.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 403 }), {
        code: 'bad_request',
        message: 'Server says why',
      }),
    )
    renderContactOwner(<Harness />)
    await openPicker(user)
    expect(
      await screen.findByText('workflow.nodes.humanInputV2.recipients.loadError'),
    ).toBeVisible()
  })

  it.each(['one@example.com', 'one@example.com, two@example.com'])(
    'adds valid one-time email input %s',
    async (input) => {
      contactApi.options.mockResolvedValue({ data: [], total: 0, page: 1, limit: 20 })
      const user = userEvent.setup(),
        observe = vi.fn()
      renderContactOwner(<Harness observe={observe} />)
      await user.type(await screen.findByRole('combobox'), input)
      await user.click(await screen.findByRole('option', { name: /recipients\.addEmail/ }))
      expect(observe).toHaveBeenLastCalledWith(
        input.split(',').map((email) => ({ type: 'onetime_email', email: email.trim() })),
      )
      await waitFor(() => expect(field()).toHaveFocus())
    },
  )

  it.each(['john..doe@example.com', 'same@example.com, SAME@example.com'])(
    'rejects invalid or duplicated email input %s',
    async (input) => {
      contactApi.options.mockResolvedValue({ data: [], total: 0, page: 1, limit: 20 })
      const user = userEvent.setup(),
        observe = vi.fn()
      renderContactOwner(<Harness observe={observe} />)
      await user.type(await screen.findByRole('combobox'), input)
      await screen.findByRole('option', { name: /recipients\.addEmail/ })
      await user.keyboard('{Enter}')
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'workflow.nodes.humanInputV2.recipients.emailInvalidOrDuplicate',
      )
      expect(field()).toHaveAttribute('aria-invalid', 'true')
      expect(field()).toHaveValue(input)
      expect(observe).not.toHaveBeenCalled()
    },
  )

  it('keeps the text and reports an error when Enter finds nothing to add', async () => {
    contactApi.options.mockResolvedValue({ data: [], total: 0, page: 1, limit: 20 })
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await user.type(await screen.findByRole('combobox'), 'nobody')
    await waitFor(() => expect(contactApi.options.mock.lastCall![0].query.keyword).toBe('nobody'))
    await screen.findByText(/recipients\.resultCount/)
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('alert')).toBeVisible()
    expect(field()).toHaveValue('nobody')
    expect(observe).not.toHaveBeenCalled()
  })

  it('offers the contact with the typed email first and does not offer the same email again', async () => {
    const partial = { ...organizationContact, email: `x${contact.email}` }
    contactApi.options.mockResolvedValue({ data: [partial, contact], total: 2, page: 1, limit: 20 })
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await user.type(await screen.findByRole('combobox'), contact.email.toUpperCase())
    await screen.findByRole('option', { name: /^Evan Zhang/ })
    expect(screen.queryByRole('option', { name: /recipients\.addEmail/ })).not.toBeInTheDocument()
    await user.keyboard('{Enter}')
    expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
  })

  it('offers a new email before contacts that only partly match it', async () => {
    const partial = { ...contact, email: 'evan@example.com.cn' }
    contactApi.options.mockResolvedValue({ data: [partial], total: 1, page: 1, limit: 20 })
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await user.type(await screen.findByRole('combobox'), 'evan@example.com')
    await screen.findByRole('option', { name: /^Evan Zhang/ })
    await user.keyboard('{Enter}')
    expect(observe).toHaveBeenLastCalledWith([{ type: 'onetime_email', email: 'evan@example.com' }])
  })

  it('shows where a contact comes from and how to reach it before it is selected', async () => {
    contactApi.options.mockResolvedValue({
      data: [{ ...organizationContact, im_providers: ['feishu', 'slack', 'feishu'] }],
      total: 1,
      page: 1,
      limit: 20,
    })
    const user = userEvent.setup()
    renderContactOwner(<Harness />)
    await openPicker(user)
    const option = await screen.findByRole('option', { name: /^Amanda Lin/ })
    expect(within(option).getByText('contacts.type.platform')).toBeVisible()
    expect(
      within(option)
        .getAllByRole('img')
        .map((image) => image.getAttribute('aria-label')),
    ).toEqual(['Feishu', 'Slack'])
    expect(within(option).queryByRole('button')).not.toBeInTheDocument()
  })

  it('ignores Enter while Safari reports an unfinished composition', async () => {
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    const input = await screen.findByRole('combobox')
    fireEvent.change(input, { target: { value: 'one@example.com' } })
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 })
    expect(observe).not.toHaveBeenCalled()
  })

  it('opens variable selection with slash and preserves other recipient types', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(<Harness initial={[{ type: 'initiator' }]} observe={observe} />)
    await user.click(await screen.findByRole('combobox'))
    await user.keyboard('/')
    await user.click(await screen.findByRole('button', { name: 'Requester email' }))
    expect(observe).toHaveBeenLastCalledWith([
      { type: 'initiator' },
      { type: 'dynamic_email', selector: ['start', 'owner_email'] },
    ])
  })

  it('remembers the source filter when the picker reopens', async () => {
    const user = userEvent.setup()
    renderContactOwner(<Harness />)
    await openPicker(user)
    const workspaceFilter = () =>
      screen.getByRole('radio', {
        name: 'workflow.nodes.humanInputV2.recipients.contactSource.workspace',
      })
    await user.click(workspaceFilter())
    expect(workspaceFilter()).toBeChecked()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())
    await openPicker(user)
    expect(workspaceFilter()).toBeChecked()
  })

  it('keeps configured contact chips neutral while lookup is pending or fails', async () => {
    let fail!: (error: Error) => void
    const observe = vi.fn()
    const contactId = '01a18af0-7d52-795b-b6a0-b96bdd8a119f'
    contactApi.batch.mockImplementation(
      () =>
        new Promise((_, reject) => {
          fail = reject
        }),
    )
    renderContactOwner(
      <Harness initial={[{ type: 'contact', contact_id: contactId }]} observe={observe} />,
    )
    await waitFor(() => expect(contactApi.batch).toHaveBeenCalled())
    const pendingChip = screen.getByLabelText('workflow.nodes.humanInputV2.recipients.loading')
    expect(pendingChip).not.toHaveAttribute('aria-invalid', 'true')
    expect(pendingChip).toHaveAccessibleDescription(contactId)
    expect(within(pendingChip).getByText(contactId)).toHaveClass('sr-only')
    expect(
      screen.queryByText('workflow.nodes.humanInputV2.error.recipientInvalid'),
    ).not.toBeInTheDocument()
    await act(async () => fail(new Error('offline')))
    // React Query notifies observers on a later macrotask, which act() does not wait for.
    const failedChip = await screen.findByLabelText(
      'workflow.nodes.humanInputV2.recipients.loadError',
    )
    expect(failedChip).not.toHaveAttribute('aria-invalid', 'true')
    expect(failedChip).toHaveAccessibleDescription(contactId)
    expect(within(failedChip).getByText(contactId)).toHaveClass('sr-only')
    expect(
      screen.queryByText('workflow.nodes.humanInputV2.error.recipientInvalid'),
    ).not.toBeInTheDocument()
    expect(observe).not.toHaveBeenCalled()
  })

  it('marks an authoritatively deleted contact invalid without dropping the configured recipient', async () => {
    const observe = vi.fn()
    contactApi.batch.mockResolvedValue({ data: [] })
    renderContactOwner(
      <Harness initial={[{ type: 'contact', contact_id: 'deleted' }]} observe={observe} />,
    )
    expect(
      await screen.findByText('workflow.nodes.humanInputV2.error.recipientInvalid'),
    ).toBeInTheDocument()
    const deletedChip = screen.getByLabelText('contacts.details.notFound')
    expect(deletedChip).toHaveAttribute('aria-invalid', 'true')
    expect(deletedChip).toHaveAccessibleDescription(/deleted/)
    expect(observe).not.toHaveBeenCalled()
  })

  it('shows the count for an existing workspace recipient to a workspace manager', async () => {
    renderContactOwner(<Harness initial={[{ type: 'all_workspace_contacts' }]} />)
    expect(await screen.findByText('7')).toBeVisible()
  })

  it('shows the workspace recipient count in the picker to a workspace manager', async () => {
    const user = userEvent.setup()
    renderContactOwner(<Harness />)
    await openPicker(user)
    const workspace = await screen.findByRole('option', { name: 'QA workspace' })
    expect(await within(workspace).findByText('7')).toBeVisible()
  })

  it('selects all workspace contacts without reading the directory for a count', async () => {
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />, 'editor')
    await openPicker(user)
    const workspace = await screen.findByRole('option', { name: 'QA workspace' })
    expect(within(workspace).queryByText('7')).not.toBeInTheDocument()
    await user.click(workspace)
    expect(observe).toHaveBeenLastCalledWith([{ type: 'all_workspace_contacts' }])
    expect(screen.queryByText('7')).not.toBeInTheDocument()
    expect(contactApi.contacts).not.toHaveBeenCalled()
  })

  it('preserves readonly recipients without editable actions', async () => {
    renderContactOwner(<Harness initial={[{ type: 'contact', contact_id: contact.id }]} readonly />)
    expect(await screen.findByText(contact.name)).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /recipients.remove/ })).not.toBeInTheDocument()
    expect(contactApi.options).not.toHaveBeenCalled()
  })
})

describe('recipient keyboard editing preserves existing behavior', () => {
  it.each(['{Enter}', ' '])(
    'opens a selected contact information button with %s without editing recipients',
    async (key) => {
      const user = userEvent.setup(),
        observe = vi.fn()
      renderContactOwner(
        <Harness initial={[{ type: 'contact', contact_id: contact.id }]} observe={observe} />,
      )
      const info = await screen.findByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ })
      info.focus()
      await user.keyboard(key)
      const dialog = await screen.findByRole('dialog', { name: contact.name })
      expect(within(dialog).getByText(contact.email)).toBeVisible()
      expect(dialog).toHaveFocus()
      await user.keyboard('{Delete}{Backspace}')
      expect(observe).not.toHaveBeenCalled()
      await user.keyboard('{Escape}')
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(info).toHaveFocus()
      expect(observe).not.toHaveBeenCalled()
    },
  )

  it.each(['{Delete}', '{Backspace}'])(
    '%s on a contact information button cannot remove its recipient',
    async (key) => {
      const user = userEvent.setup(),
        observe = vi.fn()
      renderContactOwner(
        <Harness initial={[{ type: 'contact', contact_id: contact.id }]} observe={observe} />,
      )
      const info = await screen.findByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ })
      info.focus()
      await user.keyboard(key)
      expect(observe).not.toHaveBeenCalled()
      expect(info).toHaveFocus()
    },
  )

  it('keeps selected contact information keyboard accessible in readonly mode', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(
      <Harness
        initial={[{ type: 'contact', contact_id: contact.id }]}
        observe={observe}
        readonly
      />,
    )
    const info = await screen.findByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ })
    info.focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('dialog', { name: contact.name })).toBeVisible()
    await user.keyboard('{Delete}{Backspace}{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(info).toHaveFocus()
    expect(observe).not.toHaveBeenCalled()
  })

  it.each(['{Delete}', '{Backspace}'])(
    'retains chip arrow navigation and %s removal outside information controls',
    async (key) => {
      const user = userEvent.setup(),
        observe = vi.fn()
      renderContactOwner(
        <Harness
          initial={[
            { type: 'contact', contact_id: contact.id },
            { type: 'initiator' },
            { type: 'onetime_email', email: 'last@example.com' },
          ]}
          observe={observe}
        />,
      )
      await screen.findByText(contact.name)
      await user.click(field())
      await user.keyboard('{Escape}{ArrowLeft}')
      expect(screen.getByLabelText('last@example.com', { selector: 'div' })).toHaveFocus()
      await user.keyboard('{ArrowLeft}')
      expect(
        screen.getByLabelText('workflow.nodes.humanInputV2.recipients.type.initiator', {
          selector: 'div',
        }),
      ).toHaveFocus()
      await user.keyboard('{ArrowRight}')
      expect(screen.getByLabelText('last@example.com', { selector: 'div' })).toHaveFocus()
      await user.keyboard(key)
      expect(observe).toHaveBeenLastCalledWith([
        { type: 'contact', contact_id: contact.id },
        { type: 'initiator' },
      ])
    },
  )

  it('does not clear configured recipients with Escape, whether the popup is open or closed', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(
      <Harness
        initial={[{ type: 'initiator' }, { type: 'onetime_email', email: 'keep@example.com' }]}
        observe={observe}
      />,
    )
    await user.click(await screen.findByRole('combobox'))
    await user.keyboard('{Escape}')
    await user.keyboard('{Escape}')
    expect(observe).not.toHaveBeenCalled()
    expect(
      screen.getByRole('button', { name: /recipients.remove.*keep@example.com/ }),
    ).toBeInTheDocument()
  })

  it('Backspace in an empty input immediately removes only the preceding recipient', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(
      <Harness
        initial={[{ type: 'initiator' }, { type: 'onetime_email', email: 'last@example.com' }]}
        observe={observe}
      />,
    )
    await user.click(await screen.findByRole('combobox'))
    await user.keyboard('{Backspace}')
    expect(observe).toHaveBeenLastCalledWith([{ type: 'initiator' }])
    expect(field()).toHaveFocus()
  })

  it('retains text while deleting a character instead of deleting a recipient', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(<Harness initial={[{ type: 'initiator' }]} observe={observe} />)
    await user.type(await screen.findByRole('combobox'), 'ab')
    await user.keyboard('{Backspace}')
    expect(field()).toHaveValue('a')
    expect(observe).not.toHaveBeenCalled()
  })

  it('selects the first matching contact on Enter without requiring a pointer click', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await user.type(await screen.findByRole('combobox'), 'Evan')
    await screen.findByRole('option', { name: /^Evan Zhang/ })
    await user.keyboard('{Enter}')
    expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
  })

  it('does not commit an old search result when Enter is pressed during a new keyword debounce', async () => {
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await openPicker(user)
    await screen.findByRole('option', { name: /^Evan Zhang/ })
    await user.type(field(), 'Amanda')
    expect(screen.queryByRole('option', { name: /^Evan Zhang/ })).not.toBeInTheDocument()
    await user.keyboard('{Enter}')
    expect(observe).not.toHaveBeenCalled()
    expect(
      contactApi.options.mock.calls.every(
        ([input]) => !input.query.keyword || input.query.keyword === 'Amanda',
      ),
    ).toBe(true)
  })

  it('does not choose all workspace contacts on Enter while contacts are loading', async () => {
    contactApi.options.mockImplementation(() => new Promise(() => {}))
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await user.type(await screen.findByRole('combobox'), 'QA')
    await waitFor(() => expect(contactApi.options.mock.lastCall![0].query.keyword).toBe('QA'))
    await user.keyboard('{Enter}')
    expect(observe).not.toHaveBeenCalled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(field()).toHaveValue('QA')
  })

  it('does not choose all workspace contacts on Enter after the search fails', async () => {
    contactApi.options.mockRejectedValue(new Error('offline'))
    const user = userEvent.setup()
    const observe = vi.fn()
    renderContactOwner(<Harness observe={observe} />)
    await user.type(await screen.findByRole('combobox'), 'QA')
    await screen.findByRole('option', { name: 'common.operation.retry' })
    await user.keyboard('{Enter}')
    expect(observe).not.toHaveBeenCalled()
  })

  it('requests a page once while it loads and retries only that page after it fails', async () => {
    let fail!: (error: Error) => void
    contactApi.options.mockImplementation(({ query }) =>
      query.page === 1
        ? Promise.resolve({ data: [contact], total: 40, page: 1, limit: 20 })
        : new Promise((_, reject) => {
            fail = reject
          }),
    )
    const user = userEvent.setup()
    renderContactOwner(<Harness />)
    await openPicker(user)
    const more = await screen.findByRole('option', { name: 'workflow.common.loadMore' })
    await user.click(more)
    await waitFor(() => expect(more).toHaveAttribute('aria-disabled', 'true'))
    await user.click(more)
    const pages = () => contactApi.options.mock.calls.map(([input]) => input.query.page)
    expect(pages()).toEqual([1, 2])

    await act(async () => fail(new Error('offline')))
    await user.click(await screen.findByRole('option', { name: 'common.operation.retry' }))
    await waitFor(() => expect(pages()).toEqual([1, 2, 2]))
  })

  it('replaces the selected contact that has the same email, in place', async () => {
    contactApi.options.mockResolvedValue({
      data: [contact, { ...organizationContact, email: contact.email }],
      total: 2,
      page: 1,
      limit: 20,
    })
    const user = userEvent.setup(),
      observe = vi.fn()
    renderContactOwner(
      <Harness
        initial={[{ type: 'initiator' }, { type: 'contact', contact_id: contact.id }]}
        observe={observe}
      />,
    )
    await waitFor(() => expect(contactApi.batch).toHaveBeenCalled())
    const picker = await openPicker(user)
    const option = await within(picker).findByRole('option', { name: /^Amanda Lin/ })
    expect(within(option).getByText(/recipients\.duplicateSource.*Evan Zhang/)).toBeVisible()
    await user.click(option)
    expect(observe).toHaveBeenLastCalledWith([
      { type: 'initiator' },
      { type: 'contact', contact_id: organizationContact.id },
    ])
  })
})
