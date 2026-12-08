import type { ConversationWithSummary } from '@dify/contracts/api/console/apps/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  logExportAccountId,
  logExportResultDismissHandlers,
} from '@/features/log-export/__tests__/test-helpers'
import appLog from '@/i18n/locales/en-US/app-log.json'
import time from '@/i18n/locales/en-US/time.json'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'

// boundary: Use shipped labels so the test measures the controls as users see them.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: appLogCopy } = await import('@/i18n/locales/en-US/app-log.json')
  const { default: timeCopy } = await import('@/i18n/locales/en-US/time.json')
  const mock = createReactI18nextMock({
    ...appLogCopy,
    ...timeCopy,
    'export.previewConversationCount': appLogCopy['export.previewConversationCount_one'].replace(
      '{{count, number}}',
      '{{count}}',
    ),
    'export.previewRowCount': appLogCopy['export.previewRowCount_other'].replace(
      '{{count, number}}',
      '{{count}}',
    ),
  })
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

const appId = '9c3a7d1e-26e4-4c36-8d49-5e27f8c3a901'
const sampleConversation: ConversationWithSummary = {
  id: 'conversation-1',
  name: 'How do I get a refund?',
  summary: 'How do I get a refund?',
  from_end_user_id: 'e0c627f9-78d3-4dce-86a0-a19e245f465b',
  from_end_user_session_id: 'user-1024',
  from_source: 'api',
  annotated: false,
  status: 'normal',
  message_count: 2,
  created_at: 1794951000,
  updated_at: 1794951120,
}

const fake = setupFakeApi({
  console: {
    workspaces: { current: { logExports: logExportResultDismissHandlers } },
    apps: {
      byAppId: {
        annotations: { count: { get: () => ({ count: 0 }) } },
        chatConversations: {
          get: () => ({
            data: [sampleConversation],
            total: 1,
            page: 1,
            limit: 10,
            has_more: false,
          }),
          identityOptions: { get: () => ({ data: [] }) },
        },
        conversationLogExports: {
          latest: { get: () => ({ task: null }) },
          preview: { get: () => ({ counts: { conversation_count: 1, message_count: 2 } }) },
        },
      },
    },
  },
})

async function renderExportDialog() {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { id: logExportAccountId, timezone: 'UTC' },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: 'COMMUNITY' },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const screen = await render(
    <ConsoleProvider>
      <UrlState>
        <Logs
          appDetail={createAppDetailFixture({
            id: appId,
            mode: 'advanced-chat',
            name: 'Support Assistant',
          })}
        />
      </UrlState>
    </ConsoleProvider>,
  )

  await screen.getByRole('button', { name: appLog['export.title'] }).click()
  return page.getByRole('dialog', { name: appLog['export.title'] })
}

it('keeps custom date controls and filter values aligned inside a narrow export dialog', async () => {
  await page.viewport(320, 900)
  const dialog = await renderExportDialog()
  const period = dialog.getByRole('combobox', { name: appLog['export.timeRange'] })
  const clearPeriod = dialog.getByRole('button', {
    name: appLog['export.clearFilter'].replace('{{label}}', appLog['export.timeRange']),
  })
  await expect.element(period).toHaveTextContent(appLog['filter.period.last7days'])
  await expect.element(clearPeriod).not.toBeInTheDocument()

  await period.click()
  await page.getByRole('option', { name: appLog['filter.period.custom'] }).click()
  const startDate = dialog.getByRole('button', { name: new RegExp(`^${time['picker.from']} `) })
  const endDate = dialog.getByRole('button', { name: new RegExp(`^${time['picker.to']} `) })
  await expect.element(dialog.getByText(time['picker.from'], { exact: true })).toBeVisible()
  await expect.element(dialog.getByText(time['picker.to'], { exact: true })).toBeVisible()
  const status = dialog.getByRole('combobox', { name: appLog['export.annotationStatus'] })
  const identity = dialog.getByRole('combobox', { name: appLog['table.header.endUser'] })
  const filters = [period, startDate, endDate, status, identity]
  for (const filter of filters) await expect.element(filter).toBeVisible()

  const bounds = dialog.element().getBoundingClientRect()
  for (const filter of filters) {
    const { left, right } = filter.element().getBoundingClientRect()
    expect(left).toBeGreaterThan(bounds.left)
    expect(right).toBeLessThan(bounds.right)
  }
  expect(startDate.element().getBoundingClientRect().right).toBeLessThan(
    endDate.element().getBoundingClientRect().left,
  )

  await status.click()
  const notAnnotated = appLog['filter.annotation.not_annotated']
  await page.getByRole('option', { name: notAnnotated, exact: true }).click()
  await expect.element(status).toHaveTextContent(notAnnotated)

  await expect.element(clearPeriod).toBeVisible()
  const periodChevron = period.element().querySelector('[aria-hidden="true"]')
  expect(periodChevron).not.toBeNull()
  expect(periodChevron!.checkVisibility()).toBe(true)
  expect(clearPeriod.element().getBoundingClientRect().right).toBeLessThanOrEqual(
    periodChevron!.getBoundingClientRect().left,
  )

  await clearPeriod.click()
  await expect.element(period).toHaveTextContent(appLog['filter.period.last7days'])
  await expect.element(period).toHaveFocus()
  await expect.element(startDate).not.toBeInTheDocument()
  await expect.element(endDate).not.toBeInTheDocument()
  await expect.element(clearPeriod).not.toBeInTheDocument()
  await expect.element(status).toHaveTextContent(notAnnotated)

  const clearStatus = dialog.getByRole('button', {
    name: appLog['export.clearFilter'].replace('{{label}}', appLog['export.annotationStatus']),
  })
  await clearStatus.click()
  await expect.element(status).toHaveTextContent(appLog['filter.annotation.all'])
  await expect.element(clearStatus).not.toBeInTheDocument()
})

it('keeps the export dialog height stable while recounting after an identity change', async () => {
  await page.viewport(768, 900)
  const { preview } = fake.console.apps.byAppId.conversationLogExports
  preview.get.mockResolvedValueOnce({ counts: { conversation_count: 1, message_count: 4 } })

  const dialog = await renderExportDialog()
  const count = dialog.getByRole('status')
  await expect.element(count).toHaveTextContent('1 conversation · 4 CSV rows')
  await expect.element(dialog.getByText(appLog['export.previewChatflowDescription'])).toBeVisible()
  const dialogHeight = () => (dialog.element() as HTMLElement).offsetHeight
  const initialHeight = dialogHeight()

  const recount = hold(preview.get)
  await dialog.getByRole('combobox', { name: appLog['table.header.endUser'] }).click()
  await page.getByRole('option', { name: /^user-1024 · / }).click()
  await recount.arrived
  await expect.element(count).toHaveTextContent(appLog['export.loading'])
  await expect.element(dialog.getByRole('button', { name: appLog['export.submit'] })).toBeDisabled()
  expect(dialogHeight()).toBe(initialHeight)

  recount.release()
  await expect.element(count).toHaveTextContent('1 conversation · 2 CSV rows')
  expect(dialogHeight()).toBe(initialHeight)
})
