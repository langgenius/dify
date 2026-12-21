import { page, userEvent } from 'vite-plus/test/browser'
import { contact, contactApi, organizationContact, resetContactApi } from './fixtures/contact-api'
import { renderRecipients } from './fixtures/render-recipients'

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
