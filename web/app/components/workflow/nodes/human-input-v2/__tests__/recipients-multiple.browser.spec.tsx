import { page, userEvent } from 'vite-plus/test/browser'
import { contact, contactApi, organizationContact, resetContactApi } from './fixtures/contact-api'
import { renderRecipients } from './fixtures/render-recipients'

const list = [
  { ...contact, id: 'first', name: 'First person', email: 'first@example.com' },
  organizationContact,
  contact,
]

beforeEach(() => {
  resetContactApi()
  contactApi.options.mockImplementation(async ({ query }) => {
    const data = list.filter(({ name }) => name.includes(query.keyword ?? ''))
    return { data, total: data.length, page: 1, limit: 20 }
  })
})

it('keeps the list open to choose several recipients with the pointer', async () => {
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  const first = page.getByRole('option', { name: /^First person/ })
  await userEvent.click(combobox)
  await first.click()
  await expect.element(first).toBeDisabled()
  await page.getByRole('option', { name: /^Evan Zhang/ }).click()

  expect(observe).toHaveBeenLastCalledWith([
    { type: 'contact', contact_id: 'first' },
    { type: 'contact', contact_id: contact.id },
  ])
  await expect.element(page.getByRole('listbox')).toBeVisible()
  await expect.element(combobox).toHaveFocus()

  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  client.clear()
})

it('stays on the added recipient, so another Enter changes nothing', async () => {
  const { client, observe } = await renderRecipients([])
  const amanda = page.getByRole('option', { name: /^Amanda Lin/ })
  await userEvent.click(page.getByRole('combobox'))
  await expect.element(amanda).toBeVisible()
  await userEvent.keyboard('{ArrowDown}{ArrowDown}')
  await expect.element(amanda).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(amanda).toBeDisabled()
  await expect.element(amanda).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  expect(observe).toHaveBeenCalledTimes(1)

  await userEvent.keyboard('{ArrowDown}{Enter}')
  expect(observe).toHaveBeenLastCalledWith([
    { type: 'contact', contact_id: organizationContact.id },
    { type: 'contact', contact_id: contact.id },
  ])
  client.clear()
})

it.each(['pointer', 'keyboard'])(
  'closes the list and clears the text after choosing a search result with the %s',
  async (method) => {
    const { client, observe } = await renderRecipients([])
    const combobox = page.getByRole('combobox')
    const evan = page.getByRole('option', { name: /^Evan Zhang/ })
    await userEvent.click(combobox)
    await userEvent.keyboard('Evan')
    await expect.element(evan).toHaveAttribute('data-highlighted')
    if (method === 'pointer') await evan.click()
    else await userEvent.keyboard('{Enter}')

    await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(combobox).toHaveValue('')
    await expect.element(combobox).toHaveFocus()
    expect(observe.mock.calls).toEqual([[[{ type: 'contact', contact_id: contact.id }]]])
    client.clear()
  },
)

it.each(['option', 'Enter before results load'])(
  'closes the list and clears the text after adding an email with the %s',
  async (method) => {
    const { client, observe } = await renderRecipients([])
    const combobox = page.getByRole('combobox')
    await userEvent.click(combobox)
    await expect.element(page.getByRole('listbox')).toBeVisible()
    if (method === 'option') {
      await userEvent.keyboard('new@example.com')
      await page.getByRole('option', { name: /recipients.addEmail/ }).click()
    } else {
      await userEvent.keyboard('new@example.com{Enter}')
    }
    await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(combobox).toHaveValue('')
    expect(observe.mock.calls).toEqual([[[{ type: 'onetime_email', email: 'new@example.com' }]]])
    client.clear()
  },
)

it('keeps the list and the text when the email option is invalid', async () => {
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  await userEvent.click(combobox)
  await userEvent.keyboard('john..doe@example.com')
  await page.getByRole('option', { name: /recipients.addEmail/ }).click()
  await expect.element(page.getByRole('alert')).toBeVisible()
  await expect.element(combobox).toHaveValue('john..doe@example.com')
  await expect.element(page.getByRole('listbox')).toBeVisible()
  expect(observe).not.toHaveBeenCalled()
  client.clear()
})

it('keeps the list open after removing a recipient', async () => {
  const { client, observe } = await renderRecipients()
  await userEvent.click(page.getByRole('combobox'))
  const evan = page.getByRole('option', { name: /^Evan Zhang/ })
  await expect.element(evan).toBeDisabled()
  await userEvent.keyboard('{Backspace}')
  expect(observe).toHaveBeenLastCalledWith([])
  await expect.element(evan).toBeEnabled()
  client.clear()
})
