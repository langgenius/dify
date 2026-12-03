import type { Response } from '@playwright/test'
import type { DifyWorld } from '../../support/world.ts'
import { Given, Then, When } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import { createTestApp } from '../../../support/api/apps.ts'
import { getAppSiteURL } from '../../../support/api/web-apps.ts'
import { syncRunnableWorkflowDraft } from '../../../support/api/workflows.ts'
import { createE2EResourceName } from '../../../support/naming.ts'

const CHAT_MESSAGES_URL = '**/api/chat-messages'
const GENERIC_FAILURE_REASON = 'Action failed'

/** The send request of the current scenario, kept for assertions on what the server returned. */
const sentChatResponses = new WeakMap<DifyWorld, Promise<Response>>()

/** The failure reason of the latest answer; the toast is announced from its own live region. */
const getLatestAnswerAlert = (world: DifyWorld) =>
  world.getPage().getByTestId('chat-answer-container').last().getByRole('alert')

const appModes = {
  chatbot: 'chat',
  chatflow: 'advanced-chat',
} as const

Given(
  'a shared {string} app has been created via API',
  async function (this: DifyWorld, appType: string) {
    if (!(appType in appModes)) throw new Error(`Unsupported shared chat app type "${appType}".`)
    const mode = appModes[appType as keyof typeof appModes]
    const client = this.getConsoleClient()
    const app = await createTestApp(client, createE2EResourceName('App', `Shared ${appType}`), mode)
    this.createdAppIds.push(app.id)
    this.lastCreatedAppName = app.name
    if (mode === 'advanced-chat') {
      await syncRunnableWorkflowDraft(client, app.id, {
        mode,
        answer: 'Echo: {{#sys.query#}}',
      })
      await client.apps.byAppId.workflows.publish.post({
        params: { app_id: app.id },
        body: { marked_name: '', marked_comment: '' },
      })
    }
    this.shareURL = getAppSiteURL(await client.apps.byAppId.get({ params: { app_id: app.id } }))
  },
)

const sendToPublishedChat = async (world: DifyWorld, message: string) => {
  const page = world.getPage()
  const input = page.getByPlaceholder(/^Talk to /)
  await expect(input).toBeEditable({ timeout: 30_000 })
  await input.fill(message)
  const send = page.getByRole('button', { name: 'Send', exact: true })
  await expect(send).toBeEnabled()
  sentChatResponses.set(
    world,
    page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' &&
        new URL(response.url()).pathname.endsWith('/api/chat-messages'),
    ),
  )
  await send.click()
}

When('I send {string} to the published chat', async function (this: DifyWorld, message: string) {
  await sendToPublishedChat(this, message)
})

When(
  'the connection drops while I send {string} to the published chat',
  async function (this: DifyWorld, message: string) {
    const page = this.getPage()
    let droppedRequests = 0
    await page.route(CHAT_MESSAGES_URL, async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      droppedRequests += 1
      await route.abort('internetdisconnected')
    })
    const input = page.getByPlaceholder(/^Talk to /)
    await expect(input).toBeEditable({ timeout: 30_000 })
    await input.fill(message)
    const send = page.getByRole('button', { name: 'Send', exact: true })
    await expect(send).toBeEnabled()
    await send.click()
    await expect.poll(() => droppedRequests).toBe(1)
  },
)

Then('the failed answer should show the generic failure reason', async function (this: DifyWorld) {
  const reason = getLatestAnswerAlert(this)
  await expect(reason).toHaveText(GENERIC_FAILURE_REASON, { timeout: 30_000 })
})

Then(
  'the failed answer should show the reason the server returned',
  async function (this: DifyWorld) {
    const pendingResponse = sentChatResponses.get(this)
    if (!pendingResponse) throw new Error('No chat message was sent in this scenario.')
    const response = await pendingResponse
    expect(response.status(), 'the server should reject the chat message').toBeGreaterThanOrEqual(
      400,
    )
    const body: unknown = await response.json()
    const serverReason =
      typeof body === 'object' && body !== null && 'message' in body ? body.message : undefined
    if (typeof serverReason !== 'string' || !serverReason)
      throw new Error('The rejected chat message carried no reason.')

    const reason = getLatestAnswerAlert(this)
    await expect(reason).toHaveText(serverReason, { timeout: 30_000 })
    expect(serverReason).not.toBe(GENERIC_FAILURE_REASON)
  },
)
