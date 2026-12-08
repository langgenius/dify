import type { DifyWorld } from '../../support/world.ts'
import { AfterAll, Given, Then, When } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import { createTestApp } from '../../../support/api/apps.ts'
import { getAppSiteURL } from '../../../support/api/web-apps.ts'
import { stopFakeModelServer, useFakeModel } from '../../../support/fake-model.ts'
import { createE2EResourceName } from '../../../support/naming.ts'

const ANSWER_TIMEOUT = 30_000
// The first scenario on a cold stack installs the model plugin, which may take up to 300 s.
const FAKE_MODEL_SETUP_TIMEOUT = 360_000

const scenarioFakeModels = new WeakMap<DifyWorld, ReturnType<typeof useFakeModel>>()

/** Points the workspace at the fake model for this scenario and restores it afterwards. */
const getScenarioFakeModel = async (world: DifyWorld) => {
  let fakeModel = scenarioFakeModels.get(world)
  if (!fakeModel) {
    fakeModel = useFakeModel(world.getConsoleClient())
    scenarioFakeModels.set(world, fakeModel)
    const { restore } = await fakeModel
    world.registerCleanup(restore)
  }
  return (await fakeModel).server
}

Given(
  'the fake model answers {string} with {string}',
  { timeout: FAKE_MODEL_SETUP_TIMEOUT },
  async function (this: DifyWorld, marker: string, answer: string) {
    const server = await getScenarioFakeModel(this)
    server.prependFixture({ match: { userMessage: marker }, response: { content: answer } })
  },
)

Given(
  'the fake model fails {string} with {string}',
  { timeout: FAKE_MODEL_SETUP_TIMEOUT },
  async function (this: DifyWorld, marker: string, reason: string) {
    const server = await getScenarioFakeModel(this)
    server.prependFixture({
      match: { userMessage: marker },
      response: { error: { message: reason, type: 'server_error' }, status: 500 },
    })
  },
)

Given('a Chatbot backed by the fake model has been published', async function (this: DifyWorld) {
  const client = this.getConsoleClient()
  const app = await createTestApp(
    client,
    createE2EResourceName('App', 'Fake model chatbot'),
    'chat',
  )
  this.createdAppIds.push(app.id)
  this.lastCreatedAppName = app.name
  this.shareURL = getAppSiteURL(await client.apps.byAppId.get({ params: { app_id: app.id } }))
})

When('I ask the published Chatbot {string}', async function (this: DifyWorld, message: string) {
  const page = this.getPage()
  const input = page.getByPlaceholder(/^Talk to /)
  await expect(input).toBeEditable({ timeout: ANSWER_TIMEOUT })
  await input.fill(message)
  const send = page.getByRole('button', { name: 'Send', exact: true })
  await expect(send).toBeEnabled()
  await send.click()
})

Then(
  'the published Chatbot should answer {string}',
  async function (this: DifyWorld, answer: string) {
    const latestAnswer = this.getPage().getByTestId('chat-answer-container').last()
    await expect(latestAnswer).toContainText(answer, { timeout: ANSWER_TIMEOUT })
  },
)

Then('the published Chatbot answer should fail', async function (this: DifyWorld) {
  const latestAnswer = this.getPage().getByTestId('chat-answer-container').last()
  await expect(latestAnswer.getByRole('alert')).toBeVisible({ timeout: ANSWER_TIMEOUT })
})

AfterAll(async () => {
  await stopFakeModelServer()
})
