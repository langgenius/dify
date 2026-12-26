import { page, userEvent } from 'vite-plus/test/browser'
import { contact, contactApi, resetContactApi } from './fixtures/contact-api'
import { renderRecipients } from './fixtures/render-recipients'

beforeEach(resetContactApi)

it('shows the card of the hovered contact next to its row', async () => {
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
  const card = () => document.querySelector('[data-side="left"].w-60')
  const offset = (index: number) => {
    const box = card()?.getBoundingClientRect()
    const target = row(index).element().getBoundingClientRect()
    return box && card()?.textContent?.startsWith(`CContact ${index}.`)
      ? Math.abs(box.top + box.height / 2 - (target.top + target.height / 2))
      : Number.POSITIVE_INFINITY
  }
  for (const index of [1, 4, 2]) {
    await row(index).hover()
    await expect.poll(() => offset(index)).toBeLessThanOrEqual(1)
  }
  await page.getByRole('heading', { includeHidden: true }).hover()
  await expect.poll(card).toBeNull()
  client.clear()
})

it('keeps contact rows as list options and leaves the card closed for the keyboard', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  await page.viewport(1000, 700)
  const { client } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  await userEvent.click(combobox)
  const option = page.getByRole('option', { name: /^Evan Zhang/ })
  await expect.element(option).toBeVisible()
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(option).toHaveAttribute('data-highlighted')
  const element = option.element()
  expect(element.tagName).toBe('DIV')
  expect(element.hasAttribute('tabindex') && element.getAttribute('tabindex') !== '-1').toBe(false)
  await expect.element(combobox).toHaveAttribute('aria-activedescendant', element.id)
  // Outlast PreviewCardTrigger's 150ms open delay to prove keyboard focus never opens the card.
  await vi.advanceTimersByTimeAsync(400)
  expect(document.querySelector('.w-60')).toBeNull()
  client.clear()
})

it('keeps the card open while the pointer is on it and closes it after the pointer leaves', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  await page.viewport(1000, 700)
  const { client, observe } = await renderRecipients([])
  const combobox = page.getByRole('combobox')
  await expect.element(combobox).toBeVisible()
  combobox.element().closest<HTMLElement>('.nokey')!.style.marginInlineStart = '500px'
  await userEvent.click(combobox)
  const card = page.getByRole('group', { name: 'contacts.details.channels', includeHidden: true })
  await page.getByRole('option', { name: /^Evan Zhang/ }).hover()
  await vi.advanceTimersByTimeAsync(150)
  await expect.element(card).toBeVisible()

  await card.hover()
  // Outlast PreviewCardTrigger's 150ms close delay to prove hovering the card keeps it open.
  await vi.advanceTimersByTimeAsync(400)
  await expect.element(card).toBeVisible()
  await card.click()
  await expect.element(page.getByRole('listbox')).toBeVisible()
  await expect.element(card).toBeVisible()

  await page.getByRole('heading', { includeHidden: true }).hover()
  await vi.advanceTimersByTimeAsync(150)
  await expect.element(card).not.toBeInTheDocument()
  expect(observe).not.toHaveBeenCalled()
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
