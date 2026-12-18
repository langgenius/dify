import { page, userEvent } from 'vite-plus/test/browser'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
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

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        ...logListHandlers,
        workflowAppLogs: {
          get: () => ({
            data: conversations.map(({ id, created_at }) => ({ id, created_at })),
            total: 11,
            page: 1,
            limit: 10,
            has_more: true,
          }),
        },
      },
    },
  },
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
      name: `${appLog['filter.annotationStatus']} ${appLog['filter.annotation.all']}`,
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
