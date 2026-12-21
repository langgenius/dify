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

it('shows the contact card for a hovered or keyboard-highlighted contact', async () => {
  await page.viewport(900, 700)
  contactApi.options.mockResolvedValue({
    data: [{ ...contact, im_providers: ['slack'] }, organizationContact],
    total: 2,
    page: 1,
    limit: 20,
  })
  const { client, observe } = await renderRecipients([])
  const slack = page.getByRole('img', { name: 'Slack', includeHidden: true })
  const list = page.getByRole('listbox')
  await userEvent.click(page.getByRole('combobox'))
  await page.getByRole('option', { name: /^Evan Zhang/ }).hover()
  await expect.element(slack).toBeVisible()
  await userEvent.unhover(page.getByRole('option', { name: /^Evan Zhang/ }))
  await expect.element(slack).not.toBeInTheDocument()

  await userEvent.keyboard('{ArrowDown}')
  await expect.element(slack).toBeVisible()
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(slack).not.toBeInTheDocument()
  await userEvent.keyboard('{ArrowUp}')
  await expect.element(slack).toBeVisible()

  await page.getByRole('option', { name: /recipients.type.initiator/ }).hover()
  await expect.element(slack).not.toBeInTheDocument()
  await userEvent.keyboard('{ArrowUp}{ArrowUp}')
  await expect.element(slack).toBeVisible()

  await userEvent.keyboard('{Escape}')
  await expect.element(slack).not.toBeInTheDocument()
  await expect.element(list).not.toBeInTheDocument()
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('does not open a card for the match that typing highlights', async () => {
  await page.viewport(900, 700)
  contactApi.options.mockResolvedValue({
    data: [{ ...contact, im_providers: ['slack'] }],
    total: 1,
    page: 1,
    limit: 20,
  })
  const { client } = await renderRecipients([])
  const slack = page.getByRole('img', { name: 'Slack', includeHidden: true })
  await userEvent.click(page.getByRole('combobox'))
  await userEvent.keyboard('Evan')
  await expect
    .element(page.getByRole('option', { name: /^Evan Zhang/ }))
    .toHaveAttribute('data-highlighted')
  await expect.element(slack).not.toBeInTheDocument()
  await userEvent.keyboard('{ArrowUp}{ArrowDown}')
  await expect.element(slack).toBeVisible()
  client.clear()
})

it('moves the card next to the row under the pointer or the keyboard highlight', async () => {
  await page.viewport(1000, 900)
  contactApi.options.mockResolvedValue({
    data: Array.from({ length: 5 }, (_, index) => ({
      ...contact,
      id: `contact-${index}`,
      name: `Contact ${index + 1}.`,
      email: `contact-${index}@example.com`,
    })),
    total: 5,
    page: 1,
    limit: 20,
  })
  const { client } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  await expect.element(combobox).toBeVisible()
  combobox.element().closest<HTMLElement>('.nokey')!.style.marginInlineStart = '500px'
  await userEvent.click(combobox)
  const row = (index: number) =>
    page.getByRole('option', { name: new RegExp(`^Contact ${index}\\.`) })
  const offset = (index: number) => {
    const card = document.querySelector('[data-side="left"].w-60')?.getBoundingClientRect()
    const target = row(index).element().getBoundingClientRect()
    return card
      ? Math.abs(card.top + card.height / 2 - (target.top + target.height / 2))
      : Number.POSITIVE_INFINITY
  }
  for (const index of [1, 4, 2]) {
    await row(index).hover()
    await expect.poll(() => offset(index)).toBeLessThanOrEqual(1)
  }
  await userEvent.keyboard('{ArrowDown}')
  await expect.poll(() => offset(3)).toBeLessThanOrEqual(1)
  await userEvent.keyboard('{ArrowDown}')
  await expect.poll(() => offset(4)).toBeLessThanOrEqual(1)
  client.clear()
})

it('keeps the card on the highlighted contact while the list scrolls under the pointer', async () => {
  await page.viewport(900, 700)
  contactApi.options.mockResolvedValue({
    data: Array.from({ length: 20 }, (_, index) => ({
      ...contact,
      id: `contact-${index}`,
      name: `Contact ${index + 1}.`,
      email: `contact-${index}@example.com`,
    })),
    total: 20,
    page: 1,
    limit: 20,
  })
  const { client } = await renderRecipients([])
  const cardFor = (name: string) =>
    page.getByText(name, { exact: true }).filter({ hasNot: page.getByRole('option') })
  await userEvent.click(page.getByRole('combobox'))
  await page.getByRole('option', { name: /^Contact 5\./ }).hover()
  await expect.poll(() => cardFor('Contact 5.').all().length).toBe(2)
  await userEvent.keyboard('{ArrowDown>12/}')
  await expect
    .element(page.getByRole('option', { name: /^Contact 17\./ }))
    .toHaveAttribute('data-highlighted')
  await expect.poll(() => cardFor('Contact 17.').all().length).toBe(2)
  client.clear()
})

it('chooses a contact while its card is open', async () => {
  await page.viewport(900, 700)
  contactApi.options.mockResolvedValue({
    data: [{ ...contact, im_providers: ['slack'] }],
    total: 1,
    page: 1,
    limit: 20,
  })
  const { client, observe } = await renderRecipients([])
  await userEvent.click(page.getByRole('combobox'))
  const option = page.getByRole('option', { name: /^Evan Zhang/ })
  await option.hover()
  await expect.element(page.getByRole('img', { name: 'Slack', includeHidden: true })).toBeVisible()
  await option.click()
  expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
  client.clear()
})

it('names a selected contact when its chip is hovered or focused', async () => {
  const { client, observe } = await renderRecipients()
  const chip = page.getByLabelText(/^Evan Zhang .*contactSource\.workspace$/)
  const tip = page.getByText(/^Evan Zhang · evan@example\.com/)
  await chip.hover()
  await expect.element(tip).toBeVisible()
  await userEvent.unhover(chip)
  await expect.element(tip).not.toBeInTheDocument()

  await userEvent.click(page.getByRole('combobox'))
  await userEvent.keyboard('{Escape}{ArrowLeft}')
  await expect.element(chip).toHaveFocus()
  await expect.element(tip).toBeVisible()
  await userEvent.keyboard('{Delete}')
  expect(observe).toHaveBeenLastCalledWith([])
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
