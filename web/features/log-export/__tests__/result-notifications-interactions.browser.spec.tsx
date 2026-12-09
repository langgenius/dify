import { focusManager } from '@tanstack/react-query'
import { v4 } from 'uuid'
import { page, userEvent } from 'vite-plus/test/browser'
import { logsStateCache } from '@/app/components/app/log/list-query'
import common from '@/i18n/locales/en-US/common.json'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import {
  announcement,
  announceOtherTab,
  cardRegion,
  createResult,
  createResultNotificationFixture,
  currentScope,
  dialog,
  failedCard,
  readyCard,
  renderConsole,
  retryId,
  scopeKey,
} from './result-notifications-fixtures'

vi.unmock('react-i18next')

// boundary: Supply the docs URL without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

let fixture: ReturnType<typeof createResultNotificationFixture>
const fake = setupFakeApi(() => {
  logsStateCache.clear()
  fixture = createResultNotificationFixture()
  return fixture.api
})

const resultApi = () => fake.console.workspaces.current.logExports.results
const resultActions = () => resultApi().byExportKind.byTargetId.byTaskId

afterEach(() => {
  vi.useRealTimers()
  focusManager.setFocused(undefined)
})

it('shows at most three offline results, refills on dismissal, and uses one card on narrow screens', async () => {
  await page.viewport(1280, 800)
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ app_name: 'Newest export' }),
    createResult({ task_id: retryId, app_name: 'Failed report', status: 'failed' }),
    createResult({ task_id: v4(), app_name: 'Workflow summary', kind: 'workflow' }),
    createResult({ task_id: v4(), app_name: 'Agent logs', kind: 'agent' }),
    createResult({
      task_id: v4(),
      app_name: 'Expired export',
      expires_at: '2020-01-01T00:00:00Z',
    }),
  ])
  const { screen } = await renderConsole()
  await expect.element(cardRegion().getByText('View 1 more')).toBeVisible()
  await expect.element(announcement()).toHaveTextContent('')
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect.element(cardRegion().getByText('Agent logs')).not.toBeInTheDocument()
  await cardRegion().getByRole('button', { name: 'View 1 more' }).click()
  await expect.element(cardRegion().getByText('Agent logs')).toBeVisible()
  await expect.element(cardRegion().getByRole('button', { name: 'Download' })).toHaveFocus()
  await cardRegion().getByRole('button', { name: 'Back' }).click()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect
    .element(cardRegion().getByRole('article').first().getByRole('button', { name: 'Download' }))
    .toHaveFocus()
  await cardRegion().getByRole('article').first().getByRole('button', { name: 'Close' }).click()
  await expect.element(cardRegion().getByText('Agent logs')).toBeVisible()
  await expect.poll(() => resultActions().delete.mock.calls.length).toBe(1)

  await page.viewport(390, 720)
  await expect.element(cardRegion().getByText('View 2 more')).toBeVisible()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(1)
  const bounds = cardRegion().element().getBoundingClientRect()
  expect(bounds.left).toBeGreaterThanOrEqual(0)
  expect(bounds.right).toBeLessThanOrEqual(390)
  await screen.unmount()
  await renderConsole()
  await expect.element(failedCard()).toBeVisible()
  await expect.element(cardRegion().getByText('Newest export')).not.toBeInTheDocument()
  await expect.element(cardRegion().getByText('Expired export')).not.toBeInTheDocument()
  await expect.element(announcement()).toHaveTextContent('')
  await page.viewport(1280, 800)
})

it('does not advance on a failed or filtered-empty next page, and can still reach a later page', async () => {
  await page.viewport(1280, 800)
  const current = [
    createResult({ app_name: 'First' }),
    createResult({ task_id: retryId, app_name: 'Second' }),
    createResult({ task_id: v4(), app_name: 'Third' }),
  ]
  const later = createResult({ task_id: v4(), app_name: 'Later' })
  let fail = true
  resultApi().get.mockImplementation(({ query }) => {
    if (!query.offset) return { results: current, next_offset: 3, has_active: false }
    if (query.offset === 3) {
      if (fail) throw apiError({ status: 503, message: 'Temporary outage' })
      return { results: [], next_offset: 6, has_active: false }
    }
    return { results: [later], next_offset: null, has_active: false }
  })
  await renderConsole()
  const viewMore = cardRegion().getByRole('button', { name: 'VIEW MORE' })
  await page.getByRole('button', { name: 'Workspace control' }).click()
  for (let i = 0; i < 7; i++) await userEvent.tab()
  await expect.element(viewMore).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect
    .poll(() => resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3).length, {
      timeout: 3000,
    })
    .toBe(2)
  await expect.element(viewMore).toBeEnabled()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect.element(cardRegion().getByText('First')).toBeVisible()
  fail = false
  await viewMore.click()
  await expect
    .poll(() => resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3).length)
    .toBe(3)
  await expect.element(viewMore).toBeEnabled()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect.element(cardRegion().getByText('First')).toBeVisible()
  await viewMore.click()
  await expect.element(cardRegion().getByText('Later')).toBeVisible()
  await expect.element(cardRegion().getByText('First')).not.toBeInTheDocument()
  await expect.element(cardRegion().getByRole('button', { name: 'Download' })).toHaveFocus()
  await expect.element(announcement()).toHaveTextContent('')
  await cardRegion().getByRole('button', { name: 'Back' }).click()
  await expect.element(cardRegion().getByText('First')).toBeVisible()
})

it('keeps operations and export notifications separately reachable in the real Console stack', async () => {
  await page.viewport(1280, 800)
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult(),
    createResult({ task_id: retryId }),
    createResult({ task_id: v4(), status: 'failed' }),
  ])
  fake.console.notification.get.mockResolvedValue({
    should_show: true,
    notifications: [
      {
        notification_id: 'notice-1',
        frequency: 'once',
        lang: 'en-US',
        title: 'Operations update',
        subtitle: 'Details',
        title_pic_url: '',
        body: JSON.stringify({
          main: 'Notice body',
          actions: [
            { action: 'close', action_name: 'dismiss', text: 'Dismiss notice', type: 'default' },
          ],
        }),
      },
    ],
  })
  await renderConsole(false, 'CLOUD')
  const title = page.getByText('Operations update')
  await expect.element(title).toBeVisible()
  await expect.element(cardRegion()).toBeVisible()
  const bounds = () => {
    const cards = cardRegion().element()
    const notice = Array.from(cards.parentElement!.children).find((child) =>
      child.contains(title.element()),
    )!
    return { cards: cards.getBoundingClientRect(), notice: notice.getBoundingClientRect() }
  }
  expect(bounds().cards.bottom).toBeLessThanOrEqual(bounds().notice.top)
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await page.viewport(390, 550)
  await expect.poll(() => cardRegion().getByRole('article').elements().length).toBe(1)
  expect(bounds().cards.bottom).toBeLessThanOrEqual(bounds().notice.top)
  expect(bounds().notice.right).toBeLessThanOrEqual(390)
  await page.getByRole('button', { name: 'Dismiss notice' }).click()
  await expect.element(title).not.toBeInTheDocument()
  await expect.element(cardRegion()).toBeVisible()
})

it('announces new terminal results once without announcing initial history, pagination or a repeated read', async () => {
  const old = createResult({ app_name: 'Offline result' })
  fixture.resultsByScope.set(scopeKey(currentScope), [old])
  await renderConsole()
  await expect.element(cardRegion().getByText('Offline result')).toBeVisible()
  await expect.element(announcement()).toHaveTextContent('')
  const live = announcement().element()
  const failed = createResult({ task_id: retryId, app_name: 'New failure', status: 'failed' })
  fixture.resultsByScope.set(scopeKey(currentScope), [failed, old])
  announceOtherTab()
  await expect.element(announcement()).toHaveTextContent('Log export failed: New failure')
  expect(announcement().element()).toBe(live)
  const text = live.firstChild
  const reads = resultApi().get.mock.calls.length
  announceOtherTab()
  await expect.poll(() => resultApi().get.mock.calls.length).toBeGreaterThan(reads)
  expect(live.firstChild).toBe(text)
  const ready = createResult({ task_id: v4(), app_name: 'New completion' })
  fixture.resultsByScope.set(scopeKey(currentScope), [ready, failed, old])
  announceOtherTab()
  await expect.element(announcement()).toHaveTextContent('Your log export is ready: New completion')
  expect(live.firstChild).not.toBe(text)
  fixture.resultsByScope.set(scopeKey(currentScope), [])
  announceOtherTab()
  await expect.element(cardRegion()).not.toBeInTheDocument()
  await expect.element(announcement()).toHaveTextContent('')
})

it('restores keyboard focus after a dismissed card disappears without moving focus from another control', async () => {
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult(),
    createResult({ task_id: retryId, status: 'failed' }),
  ])
  const pending = hold(resultActions().delete)
  await renderConsole()
  const other = page.getByRole('button', { name: 'Workspace control' })
  const close = readyCard().getByRole('button', { name: 'Close' })
  await other.click()
  await userEvent.tab()
  await userEvent.tab()
  await expect.element(close).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await pending.arrived
  await other.click()
  pending.release()
  await expect.element(readyCard()).not.toBeInTheDocument()
  await expect.element(other).toHaveFocus()
  await failedCard().getByRole('button', { name: 'Close' }).click()
  await expect.element(cardRegion()).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('link', { name: common['navigation.skipToMain'] }))
    .toHaveFocus()
})

it('displays inclusive Agent custom and relative ends without changing other export kinds', async () => {
  await page.viewport(1280, 800)
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ kind: 'agent', app_name: 'Custom', end: '2026-12-08T00:00:00Z' }),
    createResult({
      kind: 'agent',
      task_id: retryId,
      app_name: 'Relative',
      end: '2026-12-08T13:16:00Z',
    }),
    createResult({
      kind: 'workflow',
      task_id: v4(),
      app_name: 'Workflow',
      end: '2026-12-08T13:16:00Z',
    }),
  ])
  await renderConsole()
  await expect
    .element(cardRegion().getByRole('article').nth(0))
    .toMatchTextContent(/12\/7\/26, 11:59 PM/)
  await expect
    .element(cardRegion().getByRole('article').nth(1))
    .toMatchTextContent(/12\/8\/26, 1:15 PM/)
  await expect
    .element(cardRegion().getByRole('article').nth(2))
    .toMatchTextContent(/12\/8\/26, 1:16 PM/)
})

it('returns keyboard focus to a remaining card when the retry opener is consumed', async () => {
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ status: 'failed' }),
    createResult({ task_id: v4(), app_name: 'Other export' }),
  ])
  await renderConsole()
  await page.getByRole('button', { name: 'Workspace control' }).click()
  await userEvent.tab()
  await expect.element(failedCard().getByRole('button', { name: 'Try again' })).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(readyCard().getByRole('button', { name: 'Download' })).toHaveFocus()
})
