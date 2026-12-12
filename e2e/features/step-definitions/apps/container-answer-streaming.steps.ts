import type { DifyWorld } from '../../support/world.ts'
import { Given, Then } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import { createTestApp } from '../../../support/api/apps.ts'
import {
  observePublishedChatResponse,
  parsePublishedChatStream,
} from '../../../support/api/published-chat-stream.ts'
import { getAppSiteURL } from '../../../support/api/web-apps.ts'
import {
  containerAnswerDraft,
  scriptContainerReplies,
} from '../../../support/container-answer-streaming.ts'
import { getFakeModelServer, useFakeModel } from '../../../support/fake-model.ts'
import { roundFirstToken, startGatedModel } from '../../../support/gated-model.ts'
import { createE2EResourceName } from '../../../support/naming.ts'

Given(
  'a published Chatflow repeats a {string} Answer in a {string} with a controlled streaming model',
  { timeout: 360_000 },
  async function (this: DifyWorld, template: string, container: string) {
    if (container !== 'Loop' && container !== 'Iteration')
      throw new Error(`Unknown container: ${container}`)
    if (template !== 'simple' && template !== 'skipped outer value')
      throw new Error(`Unknown Answer template: ${template}`)
    const client = this.getConsoleClient()
    const server = await getFakeModelServer()
    const model = await startGatedModel(server)
    const registration = useFakeModel(client, model.endpointURL)
    let appCreation: ReturnType<typeof createTestApp> | undefined
    let closing = false
    // A timed-out step may still be installing the model or creating the app.
    this.registerCleanup(async () => {
      const installed = await registration.catch(() => undefined)
      await installed?.restore()
    })
    this.registerCleanup(async () => {
      const app = await appCreation?.catch(() => undefined)
      if (app) await client.apps.byAppId.delete({ params: { app_id: app.id } })
    })
    this.registerCleanup(() => {
      closing = true
      return model.stop()
    })
    await registration
    if (closing) return
    scriptContainerReplies(server)
    const { capture, stop } = observePublishedChatResponse(this.getPage())
    this.registerCleanup(stop)
    this.containerAnswerStreaming = { container, model, capture }
    appCreation = createTestApp(
      client,
      createE2EResourceName('App', `${container} answers`),
      'advanced-chat',
    )
    const app = await appCreation
    if (closing) return
    await client.apps.byAppId.workflows.draft.post({
      params: { app_id: app.id },
      body: containerAnswerDraft(container, template),
    })
    await client.apps.byAppId.workflows.publish.post({
      params: { app_id: app.id },
      body: { marked_name: '', marked_comment: '' },
    })
    this.shareURL = getAppSiteURL(await client.apps.byAppId.get({ params: { app_id: app.id } }))
  },
)

Then(
  'each round should display its first selected token before its producer finishes',
  { timeout: 120_000 },
  async function (this: DifyWorld) {
    const scenario = this.containerAnswerStreaming
    if (!scenario) throw new Error('No controlled container Chatflow was prepared.')
    const answer = this.getPage()
      .getByTestId('chat-answer-container')
      .last()
      .getByTestId('markdown-body')
    for (const gate of scenario.model.gates) {
      const firstToken = roundFirstToken(gate.round)
      await expect
        .poll(() => gate.entered || scenario.model.errors.length > 0, {
          timeout: 30_000,
          message: `round ${gate.round} must reach its first model token`,
        })
        .toBe(true)
      expect(scenario.model.errors).toEqual([])
      expect(gate.entered).toBe(true)
      // This upstream response cannot finish until the DOM assertion has succeeded.
      await expect(answer).toBeVisible({ timeout: 15_000 })
      await expect(answer).toContainText(`result: ${firstToken}`, {
        useInnerText: true,
        timeout: 15_000,
      })
      expect(
        scenario.model.errors,
        'the gated upstream stream must remain active before release',
      ).toEqual([])
      await expect(answer).not.toContainText('done')
      gate.release()
    }
  },
)

Then(
  'all three replies should appear once in order before the final Answer and workflow completion',
  async function (this: DifyWorld) {
    const scenario = this.containerAnswerStreaming
    const response = scenario?.capture.response
    if (!scenario || !response) throw new Error('No published chat request was observed.')
    expect(response.status()).toBe(200)
    const events = parsePublishedChatStream(await response.text())
    this.attach(JSON.stringify(events, null, 2), 'application/json')
    expect(scenario.model.errors).toEqual([])
    expect(events.filter((event) => event.event === 'error')).toEqual([])
    const finished = events.filter((event) => event.event === 'workflow_finished')
    expect(finished).toHaveLength(1)
    expect(finished[0]?.data?.status).toBe('succeeded')
    const terminalIndex = events.findIndex((event) => event.event === 'workflow_finished')
    const completion = scenario.container === 'Loop' ? 'loop_completed' : 'iteration_completed'
    const containerIndex = events.findIndex((event) => event.event === completion)
    expect(containerIndex).toBeGreaterThanOrEqual(0)
    expect(containerIndex).toBeLessThan(terminalIndex)
    const replies = 'result: round-0 tail;\nresult: round-1 tail;\nresult: round-2 tail;\n'
    const expected = `${replies}done`
    const answerBefore = (index: number) =>
      events
        .slice(0, index)
        .filter((event) => event.event === 'message')
        .map((event) => event.answer ?? '')
        .join('')
    expect(replies.startsWith(answerBefore(containerIndex))).toBe(true)
    expect(answerBefore(terminalIndex)).toBe(expected)
    expect(
      events
        .slice(terminalIndex + 1)
        .filter((event) => event.event === 'message' || Boolean(event.answer)),
    ).toEqual([])
    const answer = this.getPage().getByTestId('chat-answer-container').last()
    await expect(answer.getByTestId('markdown-body')).toHaveText(expected, {
      useInnerText: true,
    })
    await expect(answer.getByRole('alert')).toHaveCount(0)
  },
)
