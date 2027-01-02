import { page } from 'vite-plus/test/browser'
import appLog from '@/i18n/locales/en-US/app-log.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { hold, setupFakeApi } from '@/test/fake-api'
import { conversations, createConversation, logListHandlers, renderLogs } from './log-list-fixtures'

// boundary: Render real log labels so accessible names and layout reflect the shipped copy.
vi.mock('react-i18next', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-i18next')>()),
  ...(await import('./log-list-i18n')).createLogListI18nMock(),
}))

// boundary: Resolve the docs link without the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const fake = setupFakeApi({ console: { apps: { byAppId: logListHandlers } } })

it('shows the same fallback ID in the log row and filter and discloses the full ID on hover', async () => {
  await page.viewport(1280, 480)
  const log = { ...conversations[0]!, from_end_user_session_id: null }
  const id = log.from_end_user_id!
  fake.console.apps.byAppId.chatConversations.get.mockResolvedValue({
    data: [log],
    total: 1,
    limit: 10,
    page: 1,
    has_more: false,
  })
  const screen = await renderLogs(TEST_APP_ID)
  const cell = screen.getByRole('cell', { name: id })
  await expect.element(cell).toBeVisible()
  const fullId = screen.getByText(id).nth(1)
  await expect.element(fullId).not.toBeInTheDocument()
  await cell.getByText(id).hover()
  await expect.element(fullId).toBeVisible()
  await screen.getByRole('combobox', { name: appLog['table.header.endUser'] }).click()
  await expect
    .element(screen.getByRole('option', { name: `${id} · ${appLog['filter.identityEndUser']}` }))
    .toBeVisible()
})

it('distinguishes zero messages from missing conversation data', async () => {
  fake.console.apps.byAppId.chatConversations.get.mockResolvedValue({
    data: [
      {
        ...conversations[0]!,
        message_count: 0,
        from_end_user_id: null,
        from_end_user_session_id: null,
      },
    ],
    total: 1,
    limit: 10,
    page: 1,
    has_more: false,
  })
  const screen = await renderLogs(TEST_APP_ID)
  const row = screen.getByRole('row', { name: /Conversation 1/ })
  await expect.element(screen.getByRole('columnheader', { name: /^msg\. count$/i })).toBeVisible()
  await expect.element(row.getByRole('cell', { name: '0' })).toBeVisible()
  await expect.element(row.getByRole('cell').nth(2)).toHaveTextContent('N/A')
})

it('keeps the column headers and pagination in place while conversations scroll', async () => {
  await page.viewport(1280, 480)
  const screen = await renderLogs(TEST_APP_ID)
  const viewport = screen.getByRole('region', { name: appLog.title })
  const header = viewport.getByRole('columnheader', { name: appLog['table.header.summary'] })
  const cell = viewport.getByRole('cell', { name: 'Conversation 1' })
  const pagination = screen.getByRole('navigation', { name: 'Pagination' })
  for (const item of [header, cell, pagination]) await expect.element(item).toBeVisible()

  const headerTop = header.element().getBoundingClientRect().top
  const cellTop = cell.element().getBoundingClientRect().top
  const paginationTop = pagination.element().getBoundingClientRect().top
  viewport.element().scrollTop = 100

  expect(cell.element().getBoundingClientRect().top).toBeLessThan(cellTop)
  expect(header.element().getBoundingClientRect().top).toBeCloseTo(headerTop)
  expect(pagination.element().getBoundingClientRect().top).toBeCloseTo(paginationTop)
})

it('returns to the first log only when the next page arrives, preserving the horizontal position', async () => {
  await page.viewport(900, 440)
  const list = fake.console.apps.byAppId.chatConversations.get
  const firstPage = { data: conversations, total: 20, page: 1, limit: 10, has_more: true }
  list.mockResolvedValue(firstPage)
  const screen = await renderLogs(TEST_APP_ID)
  const viewport = screen.getByRole('region', { name: appLog.title })
  await expect.element(screen.getByRole('cell', { name: 'Conversation 10' })).toBeVisible()
  viewport.element().scrollTo(80, viewport.element().scrollHeight)
  const { scrollTop, scrollLeft } = viewport.element()
  expect(scrollTop).toBeGreaterThan(0)
  expect(scrollLeft).toBeGreaterThan(0)

  const next = hold(list)
  await screen.getByRole('button', { name: 'Next page' }).click()
  await next.arrived
  expect(viewport.element().scrollTop).toBe(scrollTop)
  next.resolve({
    ...firstPage,
    page: 2,
    has_more: false,
    data: Array.from({ length: 10 }, (_, index) => createConversation(index + 10)),
  })
  await expect.element(screen.getByRole('cell', { name: 'Conversation 11' })).toBeVisible()
  expect(viewport.element().scrollTop).toBe(0)
  expect(viewport.element().scrollLeft).toBe(scrollLeft)
})
