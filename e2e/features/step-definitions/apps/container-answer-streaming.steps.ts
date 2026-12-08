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
import { startGatedModel } from '../../../support/gated-model.ts'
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
    this.registerCleanup(model.stop)
    const { restore } = await useFakeModel(client, model.endpointURL)
    this.registerCleanup(restore)
    this.registerCleanup(() => {
      model.gates.forEach((gate) => gate.release())
    })
    scriptContainerReplies(server)
    const { capture, stop } = observePublishedChatResponse(this.getPage())
    this.registerCleanup(stop)
    this.containerAnswerStreaming = { model, capture }
    const app = await createTestApp(
      client,
      createE2EResourceName('App', `${container} answers`),
      'advanced-chat',
    )
    this.createdAppIds.push(app.id)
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
      await expect
        .poll(() => gate.entered, {
          timeout: 30_000,
          message: `round ${gate.round} must reach its first model token`,
        })
        .toBe(true)
      // This upstream response cannot finish until the DOM assertion has succeeded.
      await expect(answer).toContainText(`result: round-${gate.round}`, { timeout: 15_000 })
      expect(
        gate.returned,
        'the producer must still be blocked at the external model boundary',
      ).toBe(false)
      await expect(answer).not.toContainText('done')
      gate.release()
    }
  },
)

Then(
  'all three replies should appear once in order before the final Answer and workflow completion',
  async function (this: DifyWorld) {
    const response = this.containerAnswerStreaming?.capture.response
    if (!response) throw new Error('No published chat request was observed.')
    expect(response.status()).toBe(200)
    const events = parsePublishedChatStream(await response.text())
    this.attach(JSON.stringify(events, null, 2), 'application/json')
    expect(this.containerAnswerStreaming?.model.errors).toEqual([])
    expect(events.filter((event) => event.event === 'error')).toEqual([])
    const finished = events.filter((event) => event.event === 'workflow_finished')
    expect(finished).toHaveLength(1)
    expect(finished[0]?.data?.status).toBe('succeeded')
    const terminalIndex = events.findIndex((event) => event.event === 'workflow_finished')
    const chunks = events.filter(
      (event) => event.event === 'message' || event.event === 'text_chunk',
    )
    const expected = 'result: round-0 tail;\nresult: round-1 tail;\nresult: round-2 tail;\ndone'
    expect(chunks.map((event) => event.answer ?? '').join('')).toBe(expected)
    expect(events.slice(terminalIndex + 1).filter((event) => event.answer)).toEqual([])
    expect(
      events
        .slice(0, terminalIndex)
        .filter((event) => event.event === 'message' || event.event === 'text_chunk')
        .map((event) => event.answer ?? '')
        .join(''),
    ).toBe(expected)
    const answer = this.getPage().getByTestId('chat-answer-container').last()
    await expect(answer.getByTestId('markdown-body')).toHaveText(expected, {
      useInnerText: true,
    })
    await expect(answer.getByRole('alert')).toHaveCount(0)
  },
)
