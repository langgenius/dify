import type { ConversationWithSummary } from '@dify/contracts/api/console/apps/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import { TEST_APP_ID, TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import LogAnnotation from '../../log-annotation'

// boundary: Use the shipped toolbar copy because translation keys distort control widths.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: appLogCopy } = await import('@/i18n/locales/en-US/app-log.json')
  const { default: commonCopy } = await import('@/i18n/locales/en-US/common.json')
  const translations = Object.fromEntries(
    Object.entries({ appLog: appLogCopy, common: commonCopy }).flatMap(([namespace, copy]) =>
      Object.entries(copy).map(([key, value]) => [`${namespace}.${key}`, value]),
    ),
  )
  const mock = createReactI18nextMock(translations)
  return {
    ...original,
    ...mock,
    useTranslation: (...args: Parameters<typeof mock.useTranslation>) => ({
      ...mock.useTranslation(...args),
      ready: true,
    }),
  }
})

// boundary: Resolve the docs link without the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const createConversation = (index: number): ConversationWithSummary => ({
  id: `c4140807-dab7-4184-8945-1059af4c03${String(index).padStart(2, '0')}`,
  name: `Conversation ${index + 1}`,
  summary: 'How do I get a refund?',
  from_end_user_id: 'e0c627f9-78d3-4dce-86a0-a19e245f465b',
  from_end_user_session_id: 'user-1024',
  from_source: 'api',
  annotated: false,
  status: 'normal',
  message_count: 2,
  created_at: 1794951000,
  updated_at: 1794951120,
})

const conversations = Array.from({ length: 10 }, (_, index) => createConversation(index))

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        annotations: { count: { get: () => ({ count: 0 }) } },
        workflowAppLogs: {
          get: () => ({
            data: conversations.map(({ id, created_at }) => ({ id, created_at })),
            total: 11,
            page: 1,
            limit: 10,
            has_more: true,
          }),
        },
        chatMessages: { get: () => ({ data: [], limit: 10, has_more: false }) },
        chatConversations: {
          byConversationId: {
            get: ({ params }) => ({
              id: params.conversation_id,
              from_source: 'api',
              status: 'normal',
              annotated: false,
              message_count: 2,
            }),
          },
          get: () => ({
            data: conversations,
            total: 11,
            page: 1,
            limit: 10,
            has_more: true,
          }),
          identityOptions: { get: () => ({ data: [] }) },
        },
      },
    },
  },
})

function renderLogs(
  appId: string,
  mode: 'advanced-chat' | 'completion' | 'workflow' = 'advanced-chat',
) {
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone: 'UTC' },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: 'COMMUNITY' },
  })
  seedAppDetail(queryClient, createAppDetailFixture({ id: appId, mode, name: 'Support Assistant' }))
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  return render(
    <ConsoleProvider>
      <UrlState>
        <div className="h-dvh overflow-hidden">
          <LogAnnotation appId={appId} pageType="log" />
        </div>
      </UrlState>
    </ConsoleProvider>,
  )
}

it('clears only the opened conversation marker after the detail succeeds, even when switching rows', async () => {
  await page.viewport(1440, 900)
  const chat = fake.console.apps.byAppId.chatConversations
  const pending = hold(chat.byConversationId.get)
  const screen = await renderLogs(TEST_APP_ID)
  const first = screen.getByRole('row', { name: /Conversation 1\b/ })
  const second = screen.getByRole('row', { name: /Conversation 2\b/ })
  const unread = { name: appLog['table.unread'] }
  await expect.element(first.getByRole('cell', unread)).toBeVisible()
  await first.getByText('Conversation 1').click()
  await pending.arrived
  await expect.element(first.getByRole('cell', unread)).toBeVisible()

  const markReadThrough = (count: number) =>
    chat.get.mockResolvedValue({
      data: conversations.map((log, index) => ({
        ...log,
        read_at: index < count ? 1794951200 : null,
      })),
      page: 1,
      limit: 10,
      total: 11,
      has_more: true,
    })
  markReadThrough(1)
  pending.release()
  await expect.element(first.getByRole('cell', unread)).not.toBeInTheDocument()
  await expect.element(second.getByRole('cell', unread)).toBeVisible()
  markReadThrough(2)
  await second.getByText('Conversation 2').click()
  await expect.element(second.getByRole('cell', unread)).not.toBeInTheDocument()
  await expect.element(screen.getByRole('dialog')).toBeVisible()
})

it('shows annotation details by keyboard and click without opening the completion log', async () => {
  const detail = {
    id: 'c4140807-dab7-4184-8945-1059af4c0301',
    from_source: 'api',
    status: 'normal',
  }
  const log = {
    ...detail,
    message: { inputs: {}, query: 'Draft a reply', message: 'Draft a reply', answer: 'Thanks' },
    annotation: {
      id: 'annotation-1',
      content: 'Thank you',
      account: { id: 'author-1', name: 'Mia Chen', email: 'mia@example.com' },
      created_at: 1794951000,
    },
  }
  const added = fake.use({
    console: {
      apps: {
        byAppId: {
          completionConversations: {
            get: () => ({ page: 1, total: 1, limit: 10, has_more: false, data: [log] }),
            byConversationId: { get: () => detail },
          },
        },
      },
    },
  })
  const screen = await renderLogs(TEST_APP_ID, 'completion')
  const topic = { name: appLog['export.annotated'] }
  const trigger = screen.getByRole('button', topic)
  const annotation = page.getByRole('dialog', topic)
  await expect.element(trigger).toBeVisible()
  trigger.element().focus()
  await userEvent.keyboard('{Enter}')
  await expect.element(annotation.getByText(/Mia Chen/)).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(annotation).not.toBeInTheDocument()
  await trigger.click()
  await annotation.getByText('11-17 09:30 PM').click()
  await userEvent.keyboard('{Escape}')
  await expect.element(annotation).not.toBeInTheDocument()
  expect(
    added.console.apps.byAppId.completionConversations.byConversationId.get,
  ).not.toHaveBeenCalled()
})

it('keeps the conversation in view on read refresh and keyboard close in a narrow table', async () => {
  await page.viewport(520, 480)
  const screen = await renderLogs(TEST_APP_ID)
  const viewport = screen.getByRole('region', { name: appLog.title })
  const row = viewport.getByRole('row', { name: /Conversation 10/ })
  const trigger = row.getByRole('button')
  await expect.element(trigger).toBeVisible()
  viewport.element().scrollTop = viewport.element().scrollHeight
  const scrollTop = viewport.element().scrollTop
  expect(scrollTop).toBeGreaterThan(0)
  fake.console.apps.byAppId.chatConversations.get.mockResolvedValue({
    data: conversations.map((log, index) => ({ ...log, read_at: index === 9 ? 1794951200 : null })),
    page: 1,
    limit: 10,
    total: 11,
    has_more: true,
  })
  trigger.element().focus()
  expect(viewport.element().scrollLeft).toBe(0)
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByRole('dialog')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await expect
    .element(row.getByRole('cell', { name: appLog['table.unread'] }))
    .not.toBeInTheDocument()
  expect(viewport.element().scrollTop).toBe(scrollTop)
  expect(viewport.element().scrollLeft).toBe(0)
})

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
    .element(screen.getByRole('option', { name: `${id} · ${appLog['export.identityEndUser']}` }))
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

it.each(['advanced-chat', 'workflow'] as const)(
  'keeps %s rows and pagination reachable when filters wrap in a short panel',
  async (mode) => {
    await page.viewport(320, 256)
    const screen = await renderLogs(TEST_APP_ID, mode)
    const heading = screen.getByRole('heading', { level: 1, name: appLog.title })
    await expect.element(heading).toBeVisible()
    await expect
      .element(screen.getByText(mode === 'workflow' ? appLog.workflowSubtitle : appLog.description))
      .toBeVisible()
    const pagination = screen.getByRole('navigation', { name: 'Pagination' })
    const secondLog = screen.getByRole('table').getByRole('button').nth(1)
    await expect.element(secondLog).toBeInTheDocument()
    await userEvent.wheel(heading, { delta: { y: window.innerHeight } })
    await expect.element(secondLog).toBeInViewport({ ratio: 1 })
    await expect.element(pagination).toBeInViewport({ ratio: 1 })
    await userEvent.wheel(secondLog, { delta: { y: -window.innerHeight } })
    await expect.element(heading).toBeInViewport({ ratio: 1 })
  },
)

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

it('keeps toolbar filter controls and Export logs visible without overlapping', async () => {
  await page.viewport(1280, 900)
  const screen = await renderLogs('b17e6dc9-0c14-4d34-b983-d7c0b7a60211')

  await screen.getByRole('combobox', { name: appLog['filter.period.last7days'] }).click()
  await page.getByRole('option', { name: appLog['filter.period.custom'] }).click()

  const controls = [
    screen.getByRole('combobox', { name: appLog['filter.period.custom'] }),
    screen.getByRole('button', { name: /^time\.picker\.startDate/ }),
    screen.getByRole('button', { name: /^time\.picker\.endDate/ }),
    screen.getByRole('combobox', {
      name: `${appLog['export.annotationStatus']} ${appLog['filter.annotation.all']}`,
    }),
    screen.getByRole('combobox', { name: appLog['table.header.endUser'] }),
    screen.getByPlaceholder(common['operation.search']),
    screen.getByRole('button', { name: /^Sort by:/ }),
    screen.getByRole('button', { name: appLog['export.title'] }),
  ]
  for (const control of controls) await expect.element(control).toBeVisible()

  const boxes = controls.map((control) => control.element().getBoundingClientRect())
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i]!
      const b = boxes[j]!
      const overlaps =
        a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1
      expect(overlaps).toBe(false)
    }
  }
})
