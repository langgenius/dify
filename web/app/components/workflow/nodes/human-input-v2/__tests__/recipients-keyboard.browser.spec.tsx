import type { HumanInputV2Recipient } from '../types'
import { page, userEvent } from 'vite-plus/test/browser'
import { contact, contactApi, organizationContact, resetContactApi } from './fixtures/contact-api'
import { renderRecipients } from './fixtures/render-recipients'

beforeEach(resetContactApi)

function useDebounceClock() {
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
}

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

it('shows the same workspace recipient count in the picker and selected recipient', async () => {
  const { client, observe } = await renderRecipients([])
  const addContact = page.getByRole('button', {
    name: 'workflow.nodes.humanInputV2.recipients.addContact',
  })
  await expect.element(addContact).toBeVisible()
  expect(contactApi.memberContactCount).not.toHaveBeenCalled()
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

  const workspaceSource = page.getByRole('radio', {
    name: 'workflow.nodes.humanInputV2.recipients.contactSource.workspace',
  })
  await workspaceSource.click()
  await expect.element(workspaceSource).toBeChecked()
  await expect.element(initiator).not.toBeInTheDocument()
  await expect.element(workspace.getByText('7')).toBeVisible()
  await workspace.click()
  expect(observe).toHaveBeenLastCalledWith([{ type: 'all_workspace_contacts' }])
  await expect.element(workspace).toBeDisabled()
  const recipients = page.getByRole('toolbar', {
    name: 'workflow.nodes.humanInputV2.recipients.title',
  })
  await expect.element(recipients.getByText('7')).toBeVisible()
  expect(contactApi.memberContactCount).toHaveBeenCalledOnce()
  expect(contactApi.contacts).not.toHaveBeenCalled()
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
  useDebounceClock()
  contactApi.options.mockResolvedValue({ data: [contact], total: 1, page: 1, limit: 20 })
  const { client, observe } = await renderRecipients([])
  const option = page.getByRole('option', { name: /^Evan Zhang/ })
  await userEvent.click(page.getByRole('combobox'))
  await userEvent.keyboard(query)
  await vi.advanceTimersByTimeAsync(300)
  await expect.element(option).toHaveAttribute('data-highlighted')
  await userEvent.hover(option)
  await userEvent.unhover(option)
  await userEvent.keyboard('{Enter}')
  expect(observe).toHaveBeenLastCalledWith([{ type: 'contact', contact_id: contact.id }])
  client.clear()
})

it('does not choose another recipient on Enter when the typed contact is already added', async () => {
  useDebounceClock()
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
  await vi.advanceTimersByTimeAsync(300)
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
  await expect.element(page.getByRole('listbox')).toBeVisible()
  await expect.element(combobox).toHaveFocus()
  client.clear()
})

it('shows the result count only when the list has nothing to choose', async () => {
  useDebounceClock()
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
  await vi.advanceTimersByTimeAsync(300)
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
