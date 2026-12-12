import type { JournalEntry } from '@copilotkit/aimock'
import type { Page } from '@playwright/test'
import type { DifyWorld } from '../../support/world.ts'
import { expect } from '@playwright/test'
import { getFakeModelServer } from '../../../support/fake-model.ts'

/**
 * The harness profile selector lives in the Agent editor's Configure column and
 * renders a labelled radio group (Standard / Minimal). The minimal profile is
 * the only one that trims the run surface, so it also owns the "frontier models
 * only" warning.
 */
const harnessProfileLabels = {
  minimal: 'Minimal',
  standard: 'Standard',
} as const

export type HarnessProfile = keyof typeof harnessProfileLabels

const harnessFrontierWarning = 'Only recommended for frontier models.'

/** The message the shared Agent v2 Web app step sends; used to find this run in the model journal. */
export const agentHarnessRuntimeMessage = 'Please reply with the test success marker.'

export const getHarnessProfileSelector = (page: Page) =>
  page.getByRole('radiogroup', { name: 'Harness' })

export async function selectHarnessProfile(page: Page, profile: HarnessProfile) {
  const selector = getHarnessProfileSelector(page)

  await expect(selector).toBeVisible({ timeout: 30_000 })
  await selector.getByRole('radio', { name: harnessProfileLabels[profile], exact: true }).click()
}

export async function expectSelectedHarnessProfile(page: Page, profile: HarnessProfile) {
  await expect(
    getHarnessProfileSelector(page).getByRole('radio', {
      name: harnessProfileLabels[profile],
      exact: true,
    }),
  ).toHaveAttribute('aria-checked', 'true')
}

export async function expectMinimalHarnessWarning(page: Page) {
  await expect(page.getByText(harnessFrontierWarning)).toBeVisible({ timeout: 30_000 })
}

export async function expectPersistedHarnessProfile(
  world: DifyWorld,
  agentId: string,
  profile: HarnessProfile,
) {
  await expect
    .poll(
      async () => {
        const draft = await world
          .getConsoleClient()
          .agent.byAgentId.composer.get({ params: { agent_id: agentId } })
        return draft.agent_soul?.harness?.profile
      },
      { timeout: 30_000 },
    )
    .toBe(profile)
}

type ModelMessage = { role?: string; content?: unknown }
type ModelTool = { function?: { name?: string } }
type ModelRequestBody = { messages?: ModelMessage[]; tools?: ModelTool[] }

export type RecordedAgentModelRequest = {
  systemText: string
  toolNames: string[]
}

const messageText = (content: unknown): string => {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''

  return content
    .map((part) => {
      if (typeof part === 'string') return part
      if (part && typeof part === 'object' && 'text' in part) {
        const text = (part as { text?: unknown }).text
        return typeof text === 'string' ? text : ''
      }
      return ''
    })
    .join('')
}

const readModelRequest = (entry: JournalEntry): ModelRequestBody | undefined => {
  const body = entry.body as ModelRequestBody | null
  if (!body || !Array.isArray(body.messages)) return undefined

  return body
}

/**
 * Read the model-facing request the Agent runtime sent for this run.
 *
 * The scripted fake model journals every request it serves, so the run's tool
 * surface and instructions are observable at the exact boundary where the
 * minimal harness trims them. The user marker keeps the lookup scoped to this
 * scenario, and the last match is the request that produced the answer.
 */
export async function readAgentModelRequest(
  marker: string = agentHarnessRuntimeMessage,
): Promise<RecordedAgentModelRequest> {
  const server = await getFakeModelServer()
  const matching = server
    .getRequests()
    .map(readModelRequest)
    .filter((body): body is ModelRequestBody => body !== undefined)
    .filter((body) =>
      (body.messages ?? []).some(
        (message) => message.role === 'user' && messageText(message.content).includes(marker),
      ),
    )
  // Conversation-title generation also carries the user marker but offers no
  // tools. Prefer the actual agent request so a tool-surface assertion does not
  // read the title request by accident.
  const request = matching.find((body) => (body.tools ?? []).length > 0) ?? matching.at(-1)

  if (!request) {
    throw new Error(`No recorded Agent model request contained the user marker "${marker}".`)
  }

  return {
    systemText: (request.messages ?? [])
      .filter((message) => message.role === 'system')
      .map((message) => messageText(message.content))
      .join('\n'),
    toolNames: (request.tools ?? []).flatMap((tool) =>
      tool.function?.name ? [tool.function.name] : [],
    ),
  }
}

export async function readAgentModelMessageBodies(): Promise<ModelMessage[][]> {
  const server = await getFakeModelServer()
  return server
    .getRequests()
    .map(readModelRequest)
    .filter((body): body is ModelRequestBody => body !== undefined)
    .map((body) => body.messages ?? [])
}

export async function expectTranscriptFileInitialized() {
  await expect
    .poll(
      async () => {
        const bodies = await readAgentModelMessageBodies()
        return bodies.some((messages) =>
          messages.some((message) =>
            messageText(message.content).includes('TRANSCRIPT_FILE_EXISTS'),
          ),
        )
      },
      { timeout: 60_000 },
    )
    .toBe(true)
}

export async function expectTranscriptEditAdopted() {
  await expect
    .poll(
      async () => {
        const bodies = await readAgentModelMessageBodies()
        return bodies.some((messages) =>
          messages.some(
            (message) =>
              message.role === 'user' &&
              messageText(message.content).includes('TRANSCRIPT_EDIT_APPLIED'),
          ),
        )
      },
      { timeout: 60_000 },
    )
    .toBe(true)
}

export async function expectModelToolSurface(toolName: string) {
  const { toolNames } = await readAgentModelRequest()

  expect(toolNames).toContain(toolName)
}

export async function expectTurnStatusReceipt() {
  const { systemText } = await readAgentModelRequest()

  expect(systemText).toMatch(/\[receipt\] turn=\d+; context=/)
}
