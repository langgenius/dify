import { page, userEvent } from 'vite-plus/test/browser'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { hold, setupFakeApi } from '@/test/fake-api'
import { conversations, logListHandlers, renderLogs } from './log-list-fixtures'

// boundary: Render real log labels so accessible names and layout reflect the shipped copy.
vi.mock('react-i18next', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-i18next')>()),
  ...(await import('./log-list-i18n')).createLogListI18nMock(),
}))

// boundary: Resolve the docs link without the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        ...logListHandlers,
        chatMessages: { get: () => ({ data: [], limit: 10, has_more: false }) },
        chatConversations: {
          ...logListHandlers.chatConversations,
          byConversationId: {
            get: ({ params }) => ({
              id: params.conversation_id,
              from_source: 'api',
              status: 'normal',
              annotated: false,
              message_count: 2,
            }),
          },
        },
      },
    },
  },
})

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

it('reconciles a read committed by the server when the dialog closes before the response arrives', async () => {
  const chat = fake.console.apps.byAppId.chatConversations
  const pending = hold(chat.byConversationId.get)
  const screen = await renderLogs(TEST_APP_ID)
  const row = screen.getByRole('row', { name: /Conversation 1\b/ })
  const marker = row.getByRole('cell', { name: appLog['table.unread'] })
  await expect.element(marker).toBeVisible()
  await row.getByRole('button').click()
  await pending.arrived
  chat.get.mockResolvedValue({
    ...logListHandlers.chatConversations.get(),
    data: conversations.map((log, index) => (index ? log : { ...log, read_at: 1794951200 })),
  })
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  pending.release()
  await expect.element(marker).not.toBeInTheDocument()
  expect(chat.get).toHaveBeenCalledTimes(2)
})

it('refreshes the completion list once when an unread detail succeeds', async () => {
  const detail = {
    id: conversations[0]!.id,
    from_source: 'api',
    status: 'normal',
  }
  const log = {
    ...detail,
    message: { inputs: {}, query: 'Draft a reply', answer: 'Thanks', message: 'Draft a reply' },
  }
  const list = { data: [log], page: 1, limit: 10, total: 1, has_more: false }
  const api = fake.use({
    console: {
      apps: {
        byAppId: {
          completionConversations: {
            get: () => list,
            byConversationId: { get: () => detail },
          },
        },
      },
    },
  }).console.apps.byAppId.completionConversations
  const screen = await renderLogs(TEST_APP_ID, 'completion')
  const row = screen.getByRole('row', { name: /Draft a reply/ })
  const unread = row.getByRole('cell', { name: appLog['table.unread'] })
  await expect.element(unread).toBeVisible()
  api.get.mockResolvedValue({ ...list, data: [{ ...log, read_at: 1794951200 }] })
  await row.getByRole('button').click()
  await expect.element(unread).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  expect(api.get).toHaveBeenCalledTimes(2)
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
  const topic = { name: appLog['filter.annotated'] }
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

it('renders the conversation detail sheet with an unobstructed header close button and contained scroll', async () => {
  await page.viewport(1440, 900)
  const screen = await renderLogs(TEST_APP_ID)
  const row = screen.getByRole('row', { name: /Conversation 1\b/ })
  const trigger = row.getByRole('button')
  await trigger.click()

  const sheet = screen.getByRole('dialog', { name: appLog['detail.conversationId'] })
  await expect.element(sheet).toBeVisible()

  const closeButton = sheet.getByRole('button', { name: common['operation.close'] })
  const conversationIdText = sheet.getByText(conversations[0]!.id)
  await expect.element(closeButton).toBeVisible()
  await expect.element(conversationIdText).toBeVisible()

  const sheetRect = sheet.element().getBoundingClientRect()
  const headerElement = closeButton.element().parentElement!
  const headerRect = headerElement.getBoundingClientRect()
  const closeRect = closeButton.element().getBoundingClientRect()
  const idRect = conversationIdText.element().getBoundingClientRect()

  expect(sheetRect.right).toBe(document.documentElement.clientWidth - 8)
  expect(idRect.right).toBeLessThanOrEqual(closeRect.left)
  expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
  await expect
    .poll(() => {
      const scrollContainer = headerElement.nextElementSibling?.children[1]
      return scrollContainer ? getComputedStyle(scrollContainer).overscrollBehaviorY : undefined
    })
    .toBe('contain')

  await closeButton.click({ position: { x: 16, y: 28 } })
  await expect.element(sheet).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})
