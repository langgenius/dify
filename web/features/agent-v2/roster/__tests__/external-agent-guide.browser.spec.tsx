import { page, userEvent } from 'vite-plus/test/browser'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { apiError, hold } from '@/test/fake-api'
import {
  renderExternalRoster as render,
  server,
  setupRosterRequests,
} from './external-roster-fixture'

// boundary: observe events at the Amplitude integration.
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))
// boundary: assert the user-facing guide with the real roster translations.
vi.unmock('react-i18next')

const requests = setupRosterRequests()

const setup = (options: Parameters<typeof render>[0] = {}) =>
  render({ plan: 'professional', ...options })
const guide = () => page.getByRole('dialog')
const headerTrigger = () => page.getByRole('button', { name: 'Quick guide', exact: true })
const next = () => page.getByRole('button', { name: 'Next', exact: true })
/** Whether the demo shows `text` on screen: inside its frame and on an opaque stage. */
const demoShows = (text: string) => {
  const frame = guide().element().querySelector<HTMLElement>('[style*="aspect-ratio"]')
  const stage = frame?.firstElementChild
  const element = [...(frame?.querySelectorAll('p, span, button') ?? [])].find((node) =>
    node.textContent?.startsWith(text),
  )
  if (!frame || !stage || !element || getComputedStyle(stage).opacity !== '1') return false
  const bounds = frame.getBoundingClientRect()
  const rect = element.getBoundingClientRect()
  return (
    rect.top >= bounds.top &&
    rect.top < bounds.bottom &&
    rect.left >= bounds.left &&
    rect.right <= bounds.right + 1
  )
}
const guideEvents = () =>
  vi
    .mocked(trackEvent)
    .mock.calls.filter(([name]) => name === 'external_agent_guide')
    .map(([, properties]) => {
      const {
        workspace_id: _id,
        workspace_plan: _plan,
        ...event
      } = properties as Record<string, unknown>
      return event
    })

beforeEach(() => {
  vi.mocked(trackEvent).mockClear()
})

it('opens from the notification deep link and consumes the guide parameter', async () => {
  const { onUrlUpdate } = await setup({
    pageOwner: true,
    searchParams: '?agent_type=external&guide=true',
  })

  await expect
    .element(guide().getByRole('heading', { name: 'Connect your external agent' }))
    .toBeVisible()
  await expect.element(guide().getByText('Step 1 of 3')).toBeVisible()
  await expect.element(next()).toHaveFocus()
  await expect.poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('guide')).toBe(false)
  expect(onUrlUpdate.mock.calls.at(-1)?.[0].options.history).toBe('replace')
  expect(onUrlUpdate.mock.calls.at(-1)?.[0].queryString).toBe('?agent_type=external')
  expect(guideEvents()).toEqual([
    { action: 'opened', entry_point: 'notification' },
    { action: 'step_viewed', step: 1 },
  ])
})

it('walks the steps from the header entry and returns focus when skipped', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external' })
  await expect.element(page.getByRole('listitem', { name: 'Vendor Screening Agent' })).toBeVisible()
  await expect.element(guide()).not.toBeInTheDocument()

  await headerTrigger().click()
  await expect.element(next()).toBeVisible()
  await next().click()
  await expect
    .element(guide().getByRole('heading', { name: 'Test before using in apps' }))
    .toBeVisible()
  await expect.element(next()).toHaveFocus()

  await page.getByRole('button', { name: 'Back', exact: true }).click()
  const skip = page.getByRole('button', { name: 'Skip', exact: true })
  await expect.element(skip).toHaveFocus()
  await skip.click()

  await expect.element(guide()).not.toBeInTheDocument()
  await expect.element(headerTrigger()).toHaveFocus()
  expect(guideEvents()).toEqual([
    { action: 'opened', entry_point: 'header' },
    { action: 'step_viewed', step: 1 },
    { action: 'step_viewed', step: 2 },
    { action: 'step_viewed', step: 1 },
    { action: 'skipped', step: 1 },
  ])
})

it('records a close on the last step as skipped rather than completed', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  await next().click()
  await next().click()
  await expect
    .element(guide().getByRole('button', { name: 'Connect external agent' }))
    .toBeVisible()

  await guide().getByRole('button', { name: 'Close', exact: true }).click()

  await expect.element(guide()).not.toBeInTheDocument()
  expect(guideEvents().at(-1)).toEqual({ action: 'skipped', step: 3 })
  expect(guideEvents()).not.toContainEqual({ action: 'completed' })
})

it('records the step left from after going back from the last step', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  await next().click()
  await next().click()
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await expect
    .element(guide().getByRole('heading', { name: 'Test before using in apps' }))
    .toBeVisible()

  await userEvent.keyboard('{Escape}')

  await expect.element(guide()).not.toBeInTheDocument()
  expect(guideEvents().at(-1)).toEqual({ action: 'skipped', step: 2 })
  expect(guideEvents()).not.toContainEqual({ action: 'completed' })
})

it('clears a guide parameter that is not true without opening the guide', async () => {
  const { onUrlUpdate } = await setup({
    pageOwner: true,
    searchParams: '?agent_type=external&guide=false',
  })

  await expect
    .poll(() => onUrlUpdate.mock.calls.at(-1)?.[0].queryString)
    .toBe('?agent_type=external')
  expect(guideEvents()).toEqual([])
  await expect.element(guide()).not.toBeInTheDocument()
})

it('holds the demo on its final frame under reduced motion until played', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })

  await expect.poll(() => demoShows('Save')).toBe(true)
  await expect.element(guide().getByText('Verify connection')).not.toBeInTheDocument()
  const play = guide().getByRole('button', { name: 'Play demo', exact: true })
  await expect.element(play).toBeVisible()

  await play.click()

  await expect
    .element(guide().getByRole('button', { name: 'Pause demo', exact: true }))
    .toBeVisible()
  await expect.element(guide().getByText('Verify connection')).toBeInTheDocument()
})

it('keeps the chosen playback when moving to the next step', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  await guide().getByRole('button', { name: 'Play demo', exact: true }).click()
  await expect
    .element(guide().getByRole('button', { name: 'Pause demo', exact: true }))
    .toBeVisible()

  await next().click()

  await expect.element(guide().getByText('Step 2 of 3')).toBeVisible()
  await expect
    .element(guide().getByRole('button', { name: 'Pause demo', exact: true }))
    .toBeVisible()
})

it('plays the demo on its own when motion is allowed', async () => {
  await emulateReducedMotion(false)
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })

  await expect
    .element(guide().getByRole('button', { name: 'Pause demo', exact: true }))
    .toBeInTheDocument()
})

it('keeps a pause across steps and shows the next demo at its final frame', async () => {
  await emulateReducedMotion(false)
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  const pause = guide().getByRole('button', { name: 'Pause demo', exact: true })
  await expect.element(pause).toBeInTheDocument()
  await pause.click()
  await expect
    .element(guide().getByRole('button', { name: 'Play demo', exact: true }))
    .toBeVisible()

  await next().click()

  await expect.element(guide().getByText('Step 2 of 3')).toBeVisible()
  await expect
    .element(guide().getByRole('button', { name: 'Play demo', exact: true }))
    .toBeVisible()
  await expect.poll(() => demoShows('### B2B Lead Qualification Report')).toBe(true)

  await next().click()

  await expect.element(guide().getByText('Step 3 of 3')).toBeVisible()
  await expect.poll(() => demoShows('B2B Lead Scoring Agent')).toBe(true)
})

it('does not hand off again when a guide reopened after a hand-off is skipped', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external' })
  await headerTrigger().click()
  await next().click()
  await next().click()
  await guide().getByRole('button', { name: 'Connect external agent', exact: true }).click()
  const connectDialog = page.getByRole('dialog', { name: 'Connect external agent' })
  await expect.element(connectDialog).toBeVisible()
  await connectDialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(connectDialog).not.toBeInTheDocument()

  await headerTrigger().click()
  await expect.element(next()).toBeVisible()
  await page.getByRole('button', { name: 'Skip', exact: true }).click()

  await expect.element(guide()).not.toBeInTheDocument()
  await expect.element(headerTrigger()).toHaveFocus()
  await expect.element(connectDialog).not.toBeInTheDocument()
})

it('starts a fresh session each time the guide reopens', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external' })
  await headerTrigger().click()
  await next().click()
  await next().click()
  await expect.element(guide().getByText('Step 3 of 3')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(guide()).not.toBeInTheDocument()
  vi.mocked(trackEvent).mockClear()

  await headerTrigger().click()

  await expect.element(guide().getByText('Step 1 of 3')).toBeVisible()
  expect(guideEvents()).toEqual([
    { action: 'opened', entry_point: 'header' },
    { action: 'step_viewed', step: 1 },
  ])
})

it('hands an owner from the last step to the connect dialog', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  await next().click()
  await next().click()
  const connect = guide().getByRole('button', { name: 'Connect external agent', exact: true })
  await expect.element(connect).toHaveFocus()
  await expect.element(page.getByText(/connects external agents/)).not.toBeInTheDocument()

  await connect.click()

  const connectDialog = page.getByRole('dialog', { name: 'Connect external agent' })
  await expect.element(connectDialog).toBeVisible()
  await expect.element(connectDialog.getByRole('textbox', { name: 'A2A endpoint' })).toHaveFocus()
  expect(guideEvents().slice(-2)).toEqual([
    { action: 'cta_clicked', cta: 'connect' },
    { action: 'completed' },
  ])

  await connectDialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect
    .element(page.getByRole('button', { name: 'Connect external agent', exact: true }))
    .toHaveFocus()
})

it('hands focus to the connect dialog when the guide was opened from the header', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external' })
  await headerTrigger().click()
  await next().click()
  await next().click()

  await guide().getByRole('button', { name: 'Connect external agent', exact: true }).click()

  const endpoint = page
    .getByRole('dialog', { name: 'Connect external agent' })
    .getByRole('textbox', { name: 'A2A endpoint' })
  await expect.element(endpoint).toHaveFocus()
  await expect
    .element(page.getByRole('dialog', { name: 'Use in Workflows and Chatflows' }))
    .not.toBeInTheDocument()
  expect(document.activeElement).toBe(endpoint.element())
})

it('closes for an editor with the admin note', async () => {
  await setup({
    pageOwner: true,
    role: 'editor',
    searchParams: '?agent_type=external&guide=true',
    workspacePermissionKeys: ['app.create_and_management'],
  })
  await next().click()
  await next().click()

  await expect.element(guide().getByText(/connects external agents/)).toBeVisible()
  await expect
    .element(guide().getByRole('button', { name: 'Connect external agent' }))
    .not.toBeInTheDocument()

  await guide().getByRole('button', { name: 'Got it', exact: true }).click()
  await expect.element(guide()).not.toBeInTheDocument()
  expect(guideEvents().slice(-2)).toEqual([
    { action: 'cta_clicked', cta: 'dismiss' },
    { action: 'completed' },
  ])
})

it('reveals the sample agent on hover and tracks copying its endpoint', async () => {
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  const sample = guide().getByRole('button', { name: "Try Dify's sample agent" })
  await expect.element(sample).toBeVisible()

  await userEvent.hover(sample)
  await expect
    .element(page.getByRole('textbox', { name: 'A2A endpoint' }))
    .toHaveValue('https://byoa-template.dify.ai/t/b2b-lead-scoring/.well-known/agent-card.json')
  await expect.element(page.getByRole('textbox', { name: 'Authentication' })).toHaveValue('None')
  await expect.element(page.getByText(/Rule-based demo \(no LLM\)/)).toBeVisible()

  await page.getByRole('button', { name: 'Copy endpoint', exact: true }).click()
  expect(guideEvents().slice(-2)).toEqual([
    { action: 'sandbox_popover_opened' },
    { action: 'sandbox_url_copied' },
  ])
})

it('offers the guide and connection from the unfiltered empty state only', async () => {
  server.assets = []
  await setup({ searchParams: '?external_keyword=missing' })
  await expect.element(page.getByRole('button', { name: 'Clear filters' })).toBeVisible()
  await expect.element(page.getByRole('button', { name: 'Quick guide' })).not.toBeInTheDocument()

  await page.getByRole('button', { name: 'Clear filters' }).click()
  const emptyGuide = page.getByRole('button', { name: 'Quick guide', exact: true })
  await expect.element(emptyGuide).toBeVisible()
  await expect
    .poll(
      () => page.getByRole('button', { name: 'Connect external agent', exact: true }).all().length,
    )
    .toBe(2)

  await emptyGuide.click()
  await expect.element(guide()).toBeVisible()
  expect(guideEvents()[0]).toEqual({ action: 'opened', entry_point: 'empty_state' })
  await guide().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(guide()).not.toBeInTheDocument()

  await page.getByRole('button', { name: 'Connect external agent', exact: true }).nth(1).click()
  await expect.element(page.getByRole('dialog', { name: 'Connect external agent' })).toBeVisible()
})

it('disables connecting from the empty state when execution is disabled', async () => {
  requests.capabilities.mockResolvedValue(createExternalAgentCapabilities({ enabled: false }))
  server.assets = []
  await setup()
  const connect = page.getByRole('button', { name: 'Connect external agent', exact: true })
  await expect.poll(() => connect.all().length).toBe(2)

  await expect.element(connect.nth(0)).toBeDisabled()
  await expect.element(connect.nth(1)).toBeDisabled()
})

it('leaves connection out of the empty state for an editor', async () => {
  server.assets = []
  await setup({ role: 'editor' })
  await expect.element(page.getByRole('button', { name: 'Quick guide', exact: true })).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'Connect external agent' }))
    .not.toBeInTheDocument()
})

it('explains a disabled connection to an owner instead of offering it', async () => {
  requests.capabilities.mockResolvedValue(createExternalAgentCapabilities({ enabled: false }))
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  await next().click()
  await next().click()

  await expect
    .element(guide().getByText('External Agent execution is disabled in this deployment.'))
    .toBeVisible()
  await expect.element(guide().getByRole('button', { name: 'Got it', exact: true })).toBeVisible()
  await expect
    .element(guide().getByRole('button', { name: 'Connect external agent' }))
    .not.toBeInTheDocument()
})

it('keeps the guide on its step when the roster turns out to be inaccessible', async () => {
  const list = hold(requests.list)
  await setup({ pageOwner: true, searchParams: '?agent_type=external&guide=true' })
  await next().click()
  await expect
    .element(guide().getByRole('heading', { name: 'Test before using in apps' }))
    .toBeVisible()

  list.reject(
    apiError({ status: 403, code: 'forbidden', message: 'Workspace membership is required.' }),
  )

  await expect
    .element(page.getByText('Your workspace role does not allow viewing External Agents.'))
    .toBeVisible()
  await expect
    .element(guide().getByRole('heading', { name: 'Test before using in apps' }))
    .toBeVisible()
  await next().click()
  await expect.element(guide().getByRole('button', { name: 'Got it', exact: true })).toBeVisible()
})
