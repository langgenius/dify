import type { HumanInputV2Recipient } from '../types'
import { QueryClientProvider } from '@tanstack/react-query'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { useState } from 'react'
import { ReactFlowProvider, useKeyPress } from 'reactflow'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { installFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import { EditorResourceScope } from '../../../editor-resource/provider'
import { HooksStoreContextProvider } from '../../../hooks-store/provider'
import { createWorkflowStore, WorkflowContext } from '../../../store/workflow'
import Recipients from '../components/recipients'
import { contact, contactApi, organizationContact, resetContactApi } from './fixtures/contact-api'

function Harness({
  initial = [{ type: 'contact', contact_id: contact.id }],
  observe,
}: {
  initial?: HumanInputV2Recipient[]
  observe: (value: HumanInputV2Recipient[]) => void
}) {
  // React Flow installs this document-level listener for canvas panning, including when the
  // recipient panel is outside the canvas. Happy DOM's simulated Space click misses its cancellation.
  useKeyPress('Space')
  const [value, setValue] = useState(initial)
  return (
    <Recipients
      nodeId="hitl"
      value={value}
      readonly={false}
      isTriggerMode={false}
      onChange={(next) => {
        setValue(next)
        observe(next)
      }}
    />
  )
}

async function renderRecipients(initial?: HumanInputV2Recipient[]) {
  onTestFinished(
    installFakeApi({
      console: {
        features: { get: () => contactApi.features() },
        spec: { schemaDefinitions: { get: () => [] } },
        workspaces: {
          current: {
            tools: {
              builtin: { get: () => [] },
              api: { get: () => [] },
              workflow: { get: () => [] },
              mcp: { get: () => [] },
            },
            summary: {
              get: () => ({
                id: 'workspace-1',
                name: 'QA workspace',
                role: 'owner',
                plan: null,
                credits: null,
              }),
            },
            humanInput: {
              v2: {
                contacts: { get: () => contactApi.contacts() },
                contactOptions: {
                  get: (input) => contactApi.options({ query: input?.query ?? {} }),
                  batch: { get: (input) => contactApi.batch(input) },
                },
              },
            },
          },
        },
      },
    }),
  )
  const client = createTestQueryClient()
  const store = createStore()
  store.set(queryClientAtom, client)
  const observe = vi.fn()
  await render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <ReactFlowProvider>
          <WorkflowContext value={createWorkflowStore({})}>
            <HooksStoreContextProvider>
              <EditorResourceScope
                resource={{
                  kind: 'app',
                  collaborationEnabled: false,
                  appId: 'app-1',
                  mode: 'workflow',
                }}
              >
                <Harness initial={initial} observe={observe} />
              </EditorResourceScope>
            </HooksStoreContextProvider>
          </WorkflowContext>
        </ReactFlowProvider>
      </QueryClientProvider>
    </Provider>,
  )
  return { client, observe }
}

beforeEach(resetContactApi)

it('shows information for one-time email and all-workspace recipients saved by migration', async () => {
  const { client, observe } = await renderRecipients([
    { type: 'onetime_email', email: 'approver@example.com' },
    { type: 'all_workspace_contacts' },
    { type: 'initiator' },
  ])
  await page.getByRole('button', { name: /recipients.contactInfo.*approver@example\.com/ }).click()
  const email = page.getByRole('dialog', {
    name: 'workflow.nodes.humanInputV2.recipients.emailLabel',
  })
  await expect.element(email.getByText('approver@example.com')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(email).not.toBeInTheDocument()

  await page.getByRole('button', { name: /recipients.contactInfo.*QA workspace/ }).click()
  const workspace = page.getByRole('dialog', { name: 'QA workspace' })
  await expect
    .element(
      workspace.getByText('workflow.nodes.humanInputV2.recipients.allWorkspaceContactsDescription'),
    )
    .toBeVisible()
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('preserves native contact-information activation against the canvas Space listener', async () => {
  const { client, observe } = await renderRecipients()
  const info = page.getByRole('button', { name: /recipients.contactInfo.*Evan Zhang/ })
  const dialog = page.getByRole('dialog', { name: contact.name })
  await expect.element(info).toBeVisible()
  info.element().focus()
  await expect.element(info).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog).toBeVisible()
  await userEvent.keyboard('{Delete}{Backspace}')
  await expect.element(dialog).toBeVisible()
  expect(observe).not.toHaveBeenCalled()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(info).toHaveFocus()
  await userEvent.keyboard('{Delete}{Backspace}')
  await expect.element(info).toHaveFocus()
  expect(observe).not.toHaveBeenCalled()
  await userEvent.keyboard(' ')
  await expect.element(dialog).toBeVisible()
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('returns focus to the recipient input when Escape closes contact options', async () => {
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const options = page.getByRole('listbox')
  const source = page.getByRole('radio', {
    name: 'workflow.nodes.humanInputV2.recipients.contactSource.all',
  })
  const option = options.getByRole('option', { name: /^Evan Zhang/ })

  await page
    .getByRole('button', { name: 'workflow.nodes.humanInputV2.recipients.addContact' })
    .click()
  await expect.element(combobox).toHaveFocus()
  await expect.element(option).toBeVisible()
  await userEvent.tab()
  await expect.element(source).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(options).not.toBeInTheDocument()
  await expect.element(combobox).toHaveFocus()

  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('opens contact options from the add contact button and keeps the query on another press', async () => {
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const options = page.getByRole('listbox')
  const addContact = page.getByRole('button', {
    name: 'workflow.nodes.humanInputV2.recipients.addContact',
    includeHidden: true,
  })

  await userEvent.click(combobox)
  await userEvent.keyboard('{Escape}')
  await userEvent.tab()
  await expect.element(addContact).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(combobox).toHaveFocus()
  await expect.element(options).toBeVisible()

  await userEvent.keyboard('Evan')
  await addContact.click()
  await expect.element(combobox).toHaveFocus()
  await expect.element(combobox).toHaveValue('Evan')
  await expect.element(options).toBeVisible()
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('shows instructions and the workspace recipient count before selection', async () => {
  const { client, observe } = await renderRecipients([])
  const addContact = page.getByRole('button', {
    name: 'workflow.nodes.humanInputV2.recipients.addContact',
  })
  await expect.element(addContact).toBeVisible()
  expect(contactApi.contacts).not.toHaveBeenCalled()
  await addContact.click()

  const initiator = page.getByRole('option', {
    name: 'workflow.nodes.humanInputV2.recipients.type.initiator',
  })
  await expect
    .element(initiator)
    .toHaveAccessibleDescription('workflow.nodes.humanInputV2.recipients.initiatorDescription')
  const workspace = page.getByRole('option', { name: 'QA workspace' })
  await expect.element(workspace.getByText('7')).toBeVisible()
  await expect
    .element(workspace.getByText(/recipients.allWorkspaceContactsSubtitle.*QA workspace/))
    .toBeVisible()
  expect(contactApi.contacts).toHaveBeenCalledTimes(1)

  const workspaceSource = page.getByRole('radio', {
    name: 'workflow.nodes.humanInputV2.recipients.contactSource.workspace',
  })
  await workspaceSource.click()
  await expect.element(workspaceSource).toBeChecked()
  await expect.element(initiator).not.toBeInTheDocument()
  await expect.element(workspace.getByText('7')).toBeVisible()
  await workspace.click()
  expect(observe).toHaveBeenLastCalledWith([{ type: 'all_workspace_contacts' }])
  client.clear()
})

it('moves between the input and the source filter with Tab, then leaves the field', async () => {
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const options = page.getByRole('listbox')
  const source = page.getByRole('radio', {
    name: 'workflow.nodes.humanInputV2.recipients.contactSource.all',
  })

  await userEvent.click(combobox)
  await userEvent.keyboard('Evan')
  await expect.element(options).toBeVisible()
  await userEvent.tab()
  await expect.element(source).toHaveFocus()
  await userEvent.tab({ shift: true })
  await expect.element(combobox).toHaveFocus()
  await expect.element(options).toBeVisible()

  await userEvent.tab()
  await userEvent.tab()
  await expect.element(options).not.toBeInTheDocument()
  await expect
    .element(
      page.getByRole('button', { name: 'workflow.nodes.humanInputV2.recipients.addContact' }),
    )
    .toHaveFocus()
  await expect.element(combobox).toHaveValue('')
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it.each([
  { name: 'a name', query: 'Evan' },
  { name: 'an exact email', query: contact.email },
])('chooses the contact for $name after the pointer passes over the list', async ({ query }) => {
  contactApi.options.mockResolvedValue({ data: [contact], total: 1, page: 1, limit: 20 })
  const { client, observe } = await renderRecipients([])
  const option = page.getByRole('option', { name: /^Evan Zhang/ })
  await userEvent.click(page.getByRole('combobox'))
  await userEvent.keyboard(query)
  await expect.element(option).toHaveAttribute('data-highlighted')
  await userEvent.hover(option)
  await userEvent.unhover(option)
  await userEvent.keyboard('{Enter}')
  expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
  client.clear()
})

it('does not choose another recipient on Enter when the typed contact is already added', async () => {
  const { client, observe } = await renderRecipients()
  const added = page.getByRole('option', { name: /^Evan Zhang/ })
  const workspace = page.getByRole('option', { name: 'QA workspace' })
  contactApi.options.mockResolvedValue({
    data: [{ ...contact, name: 'QA Evan' }],
    total: 1,
    page: 1,
    limit: 20,
  })
  await userEvent.click(page.getByRole('combobox'))
  await userEvent.keyboard('QA')
  await expect.element(page.getByRole('option', { name: /^QA Evan/ })).toBeDisabled()
  await expect.element(added).not.toBeInTheDocument()
  await userEvent.hover(workspace)
  await userEvent.unhover(workspace)
  await userEvent.keyboard('{Enter}')
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('ignores a held Enter, so loading more never turns into choosing a contact', async () => {
  contactApi.options.mockImplementation(async ({ query }) => ({
    data: Array.from({ length: 20 }, (_, index) => ({
      ...contact,
      id: `contact-${query.page}-${index}`,
      name: `Page ${query.page} contact ${index + 1}`,
      email: `contact-${query.page}-${index}@example.com`,
    })),
    total: 60,
    page: query.page ?? 1,
    limit: 20,
  }))
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const more = page.getByRole('option', { name: 'workflow.common.loadMore' })
  await userEvent.click(combobox)
  await expect.element(more).toBeInTheDocument()
  await userEvent.keyboard('{ArrowUp}')
  await expect.element(more).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect
    .element(page.getByRole('option', { name: /^Page 2 contact 3\b/ }))
    .toHaveAttribute('data-highlighted')

  combobox
    .element()
    .dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', repeat: true, bubbles: true, cancelable: true }),
    )
  expect(observe).not.toHaveBeenCalled()
  await expect.element(page.getByRole('listbox')).toBeVisible()
  client.clear()
})

it('replaces a contact that has the same email with the keyboard', async () => {
  contactApi.options.mockResolvedValue({
    data: [contact, { ...organizationContact, email: contact.email }],
    total: 2,
    page: 1,
    limit: 20,
  })
  const { client, observe } = await renderRecipients()
  const combobox = page.getByRole('combobox')
  const conflict = page.getByRole('option', { name: /^Amanda Lin.*recipients.duplicateSource/ })
  await userEvent.click(combobox)
  await expect.element(conflict).toBeEnabled()
  await userEvent.keyboard('{ArrowDown}{ArrowDown}')
  await expect.element(conflict).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  expect(observe.mock.calls).toEqual([[[{ type: 'contact', contact_id: organizationContact.id }]]])
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(combobox).toHaveFocus()
  client.clear()
})

it('shows the result count only when the list has nothing to choose', async () => {
  contactApi.options.mockImplementation(async ({ query }) => ({
    data: query.keyword ? [] : [contact],
    total: query.keyword ? 0 : 1,
    page: 1,
    limit: 20,
  }))
  const { client } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const count = page.getByText(/recipients.resultCount/)
  await userEvent.click(combobox)
  await expect.element(page.getByRole('option', { name: /^Evan Zhang/ })).toBeVisible()
  await expect.element(count).toHaveClass('sr-only')

  await userEvent.keyboard('nobody')
  await expect.element(page.getByText(/recipients.resultCount.*"count":0/)).toBeVisible()
  await expect.element(count).not.toHaveClass('sr-only')
  client.clear()
})

it('loads more contacts from the last option and moves on to the new contacts', async () => {
  contactApi.options.mockImplementation(async ({ query }) => ({
    data: Array.from({ length: 20 }, (_, index) => ({
      ...contact,
      id: `contact-${query.page}-${index}`,
      name: `Page ${query.page} contact ${index + 1}`,
      email: `contact-${query.page}-${index}@example.com`,
    })),
    total: 60,
    page: query.page ?? 1,
    limit: 20,
  }))
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const more = page.getByRole('option', { name: 'workflow.common.loadMore' })
  await userEvent.click(combobox)
  await expect.element(more).toBeInTheDocument()
  await userEvent.keyboard('{ArrowUp}')
  await expect.element(more).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect
    .element(page.getByRole('option', { name: /^Page 2 contact 3\b/ }))
    .toHaveAttribute('data-highlighted')
  await expect.element(more).not.toHaveAttribute('data-highlighted')
  await expect.element(combobox).toHaveFocus()
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it.each<{ name: string; recipient: HumanInputV2Recipient }>([
  { name: 'initiator', recipient: { type: 'initiator' } },
  { name: 'all workspace contacts', recipient: { type: 'all_workspace_contacts' } },
  { name: 'dynamic email', recipient: { type: 'dynamic_email', selector: ['sys', 'email'] } },
])('shows the error color instead of the $name color on a duplicate', async ({ recipient }) => {
  const { client } = await renderRecipients([
    recipient,
    recipient,
    { type: 'onetime_email', email: 'not-an-email' },
  ])
  const toolbar = page.getByRole('toolbar', {
    name: 'workflow.nodes.humanInputV2.recipients.title',
  })
  await expect.element(toolbar).toBeVisible()
  const chips = () => [...toolbar.element().querySelectorAll(':scope > [aria-label]:not(input)')]
  await expect.poll(() => chips().length).toBe(3)
  const [first, duplicate, invalidEmail] = chips()
  const background = (element: Element | undefined) => getComputedStyle(element!).backgroundColor

  expect(first).not.toHaveAttribute('aria-invalid')
  expect(duplicate).toHaveAttribute('aria-invalid', 'true')
  expect(background(first)).not.toBe(background(invalidEmail))
  expect(background(duplicate)).toBe(background(invalidEmail))
  client.clear()
})
