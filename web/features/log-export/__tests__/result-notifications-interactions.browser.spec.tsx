import { focusManager } from '@tanstack/react-query'
import { v4 } from 'uuid'
import { page, userEvent } from 'vite-plus/test/browser'
import { logsStateCache } from '@/app/components/app/log/list-query'
import { toast } from '@/app/notifications'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import {
  createResult,
  createResultNotificationFixture,
  currentScope,
  dialog,
  failedToast,
  notificationsRegion,
  readyToast,
  renderConsole,
  retryId,
  scopeKey,
} from './result-notifications-fixtures'
import { captureLogExportDownloads, useFakeLogExportTimers } from './test-helpers'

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

beforeEach(() => {
  toast.dismiss()
})

afterEach(() => {
  vi.useRealTimers()
  focusManager.setFocused(undefined)
})

it('limits visible toasts to three, promotes overflow on user dismissal, and sends delete only on user close', async () => {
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
  const region = notificationsRegion()
  await expect.element(region.getByText(/Newest export/)).toBeVisible()
  await expect.element(region.getByText(/Expired export/)).not.toBeInTheDocument()

  const toastDialogs = () => region.getByRole('dialog').elements()
  expect(toastDialogs()).toHaveLength(4)
  expect(toastDialogs().filter((element) => !element.hasAttribute('data-limited'))).toHaveLength(3)
  expect(toastDialogs()[3]).toHaveAttribute('data-limited')

  const newestToast = region.getByRole('dialog').first()
  await newestToast.hover()
  await newestToast.getByRole('button', { name: 'Close notification' }).click()

  await expect.element(region.getByText(/Newest export/)).not.toBeInTheDocument()
  await expect.poll(() => resultActions().delete.mock.calls.length).toBe(1)
  expect(toastDialogs()).toHaveLength(3)
  expect(toastDialogs().filter((element) => !element.hasAttribute('data-limited'))).toHaveLength(3)
  await expect.element(region.getByText(/Agent logs/)).toBeInTheDocument()

  await screen.unmount()
  expect(resultActions().delete).toHaveBeenCalledTimes(1)

  await renderConsole()
  await expect.element(failedToast()).toBeVisible()
  await expect.element(region.getByText(/Newest export/)).not.toBeInTheDocument()
  await expect.element(region.getByText(/Expired export/)).not.toBeInTheDocument()
})

it('fetches the next page only after clearing the current page so older results never cover newer ones', async () => {
  await page.viewport(1280, 800)
  const firstPage = [
    createResult({ app_name: 'First' }),
    createResult({ task_id: retryId, app_name: 'Second' }),
    createResult({ task_id: v4(), app_name: 'Third' }),
  ]
  const later = createResult({ task_id: v4(), app_name: 'Later' })
  let pageOne = firstPage
  resultApi().get.mockImplementation(({ query }) => {
    if (!query.offset) return { results: pageOne, next_offset: 3, has_active: false }
    return { results: [later], next_offset: null, has_active: false }
  })
  resultActions().delete.mockImplementation(({ params }) => {
    pageOne = pageOne.filter((result) => result.task_id !== params.task_id)
  })

  await renderConsole()
  const region = notificationsRegion()
  await expect.element(region.getByText(/First/)).toBeVisible()
  expect(resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3)).toHaveLength(0)

  const closeFront = async () => {
    const front = region.getByRole('dialog').first()
    await front.hover()
    await front.getByRole('button', { name: 'Close notification' }).click()
  }

  await closeFront()
  await expect.element(region.getByText(/First/)).not.toBeInTheDocument()
  await expect.element(region.getByRole('dialog').first()).toMatchTextContent(/Second/)
  await expect.element(region.getByText(/Later/)).not.toBeInTheDocument()
  expect(resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3)).toHaveLength(0)

  await closeFront()
  await expect.element(region.getByText(/Second/)).not.toBeInTheDocument()
  await expect.element(region.getByRole('dialog').first()).toMatchTextContent(/Third/)
  expect(resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3)).toHaveLength(0)

  await closeFront()
  await expect.element(region.getByText(/Third/)).not.toBeInTheDocument()
  await expect.element(region.getByText(/Later/)).toBeVisible()
})

it('restores a toast if user dismissal fails on the server', async () => {
  await page.viewport(1280, 800)
  fixture.resultsByScope.set(scopeKey(currentScope), [createResult({ app_name: 'Retry dismiss' })])
  const pending = hold(resultActions().delete)
  await renderConsole()
  await expect.element(readyToast()).toBeVisible()

  await readyToast().hover()
  await readyToast().getByRole('button', { name: 'Close notification' }).click()
  await pending.arrived
  await expect.element(readyToast()).not.toBeInTheDocument()

  pending.reject(apiError({ status: 503, message: 'Temporary outage' }))
  await expect.element(readyToast()).toBeVisible()
  await expect.element(notificationsRegion().getByText(/Retry dismiss/)).toBeInTheDocument()
})

it('coexists with transient toasts and bottom-right InSiteMessage without overlap', async () => {
  await page.viewport(1280, 800)
  fixture.resultsByScope.set(scopeKey(currentScope), [createResult()])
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
  const noticeTitle = page.getByText('Operations update')
  await expect.element(noticeTitle).toBeVisible()
  await expect.element(readyToast()).toBeVisible()

  const toastBounds = readyToast().element().getBoundingClientRect()
  const noticeBounds = noticeTitle.element().closest('.fixed')!.getBoundingClientRect()
  expect(toastBounds.bottom).toBeLessThan(noticeBounds.top)

  toast.info('Workspace saved')
  await expect
    .element(notificationsRegion().getByRole('dialog', { name: 'Workspace saved' }))
    .toBeVisible()
  await expect.element(readyToast()).toBeInTheDocument()

  await page.getByRole('button', { name: 'Dismiss notice' }).click()
  await expect.element(noticeTitle).not.toBeInTheDocument()
  await expect.element(readyToast()).toBeInTheDocument()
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
  const region = notificationsRegion()
  await expect.element(region.getByRole('dialog').first()).toBeVisible()
  await region.getByRole('dialog').first().hover()
  await expect.element(region.getByRole('dialog').nth(0)).toMatchTextContent(/12\/7\/26, 11:59 PM/)
  await expect.element(region.getByRole('dialog').nth(1)).toMatchTextContent(/12\/8\/26, 1:15 PM/)
  await expect.element(region.getByRole('dialog').nth(2)).toMatchTextContent(/12\/8\/26, 1:16 PM/)
})

it('supports F6 keyboard navigation into a failed toast and returns focus naturally after closing the retry dialog', async () => {
  await page.viewport(1280, 800)
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ status: 'failed' }),
    createResult({ task_id: v4(), app_name: 'Other export' }),
  ])
  await renderConsole()
  await expect.element(failedToast()).toBeVisible()

  await page.getByRole('button', { name: 'Workspace control' }).click()
  await userEvent.keyboard('{F6}')
  await userEvent.tab()
  await expect.element(failedToast()).toHaveFocus()
  await userEvent.tab()
  await expect.element(failedToast().getByRole('button', { name: 'Try again' })).toHaveFocus()

  await userEvent.keyboard('{Enter}')
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(readyToast()).toBeVisible()
})

it('keeps retry dialog content mounted during close transition and cancels closing while an in-dialog retry is pending', async () => {
  const advance = useFakeLogExportTimers()
  await page.viewport(1280, 800)
  await emulateReducedMotion(false)
  const baseUiAnimations = globalThis as typeof globalThis & {
    BASE_UI_ANIMATIONS_DISABLED: boolean
  }
  const previousAnimationsDisabled = baseUiAnimations.BASE_UI_ANIMATIONS_DISABLED
  baseUiAnimations.BASE_UI_ANIMATIONS_DISABLED = false
  const style = document.createElement('style')
  style.textContent = `
    [role="dialog"][data-ending-style] {
      transition: opacity 600ms !important;
    }
  `
  document.head.append(style)
  try {
    fixture.resultsByScope.set(scopeKey(currentScope), [createResult({ status: 'failed' })])
    const { queryClient } = await renderConsole()
    await expect.element(failedToast()).toBeVisible()
    await failedToast().getByRole('button', { name: 'Try again' }).click()
    await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()

    // Let the retried task fail inside the dialog, then hold a second retry to test the pending close guard.
    await expect.poll(() => queryClient.isFetching()).toBe(0)
    fixture.finish('failed', retryId)
    await advance()
    await expect.element(dialog().getByRole('button', { name: 'Try again' })).toBeVisible()
    const secondRetryId = v4()
    const pendingRetry = hold(resultActions().post)
    await dialog().getByRole('button', { name: 'Try again' }).click()
    await pendingRetry.arrived

    await userEvent.keyboard('{Escape}')
    await expect.element(dialog()).toBeVisible()

    const downloads = captureLogExportDownloads()
    const statusRead = hold(fake.console.apps.byAppId.conversationLogExports.byTaskId.get)
    pendingRetry.resolve({ task_id: secondRetryId, status: 'pending' })
    await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
    await statusRead.arrived

    const dialogNode = dialog().element()
    await userEvent.keyboard('{Escape}')
    await expect.poll(() => dialogNode.hasAttribute('data-ending-style')).toBe(true)
    expect(dialogNode.textContent).toContain('Waiting to start…')

    // Even if a poll completes as ready while animating out, closed progress must not auto-download or consume.
    statusRead.resolve({ task_id: secondRetryId, status: 'ready', estimated_rows: 2 })
    dialogNode.getAnimations().forEach((animation) => animation.finish())
    await expect.element(dialog()).not.toBeInTheDocument()
    expect(downloads).toHaveLength(0)
    expect(
      resultActions().delete.mock.calls.filter(([input]) => input.params.task_id === secondRetryId),
    ).toHaveLength(0)
  } finally {
    baseUiAnimations.BASE_UI_ANIMATIONS_DISABLED = previousAnimationsDisabled
    style.remove()
  }
})

it('disables other failed toast retries while the retry dialog is open and remounts for a subsequent retry of the same kind', async () => {
  await page.viewport(1280, 800)
  const firstFailedId = v4()
  const secondFailedId = v4()
  const firstRetryTaskId = v4()
  const secondRetryTaskId = v4()
  const secondAppId = v4()
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ task_id: firstFailedId, app_name: 'First App', status: 'failed' }),
    createResult({
      task_id: secondFailedId,
      app_id: secondAppId,
      app_name: 'Second App',
      status: 'failed',
    }),
  ])
  resultActions().post.mockImplementation(({ params, query }) => {
    fixture.resultsByScope.set(
      scopeKey(query),
      fixture.resultPage(query).filter((result) => result.task_id !== params.task_id),
    )
    return {
      task_id: params.task_id === firstFailedId ? firstRetryTaskId : secondRetryTaskId,
      status: 'pending',
    }
  })

  await renderConsole()
  const region = notificationsRegion()
  await expect.element(region.getByText(/First App/)).toBeVisible()
  const firstToast = region.getByRole('dialog').first()
  await firstToast.getByRole('button', { name: 'Try again' }).click()
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()

  // The remaining failed toast's retry action stays disabled while the retry dialog is open.
  const secondToast = region.getByRole('dialog').first()
  await expect.element(secondToast.getByRole('button', { name: 'Try again' })).toBeDisabled()

  await userEvent.keyboard('{Escape}')
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(secondToast.getByRole('button', { name: 'Try again' })).toBeEnabled()

  await secondToast.getByRole('button', { name: 'Try again' }).click()
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
  await expect
    .poll(() => fake.console.apps.byAppId.conversationLogExports.byTaskId.get.mock.lastCall?.[0])
    .toEqual({ params: { app_id: secondAppId, task_id: secondRetryTaskId } })
})
