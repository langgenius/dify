import { page, userEvent } from 'vite-plus/test/browser'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { apiError, hold, networkError } from '@/test/fake-api'
import {
  candidates,
  disabledAgent,
  disabledAgentName,
  disconnectedAgent,
  disconnectedAgentName,
  externalAgent,
  publishedAgent,
  publishedCard,
  retryTwiceByKeyboard,
  setup,
  setupCallAgentsApi,
  unpublishedPrompt,
} from './call-agents-fixture'

vi.unmock('react-i18next')

const fake = setupCallAgentsApi()

// spec: agent-v2-authoring/retry-loading-a-configured-agent
it.each([publishedAgent, externalAgent])(
  'retries a failed $target.kind Card in the open details dialog',
  async ({ target, name }) => {
    const getCard = fake.console.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get
    getCard.mockRejectedValueOnce(networkError())
    await setup([{ agent_id: target.id, kind: target.kind }])
    await page.getByRole('listitem').getByText(name, { exact: true }).click()
    const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
    await retryTwiceByKeyboard(details.getByRole('button', { name: 'Retry' }), hold(getCard))
    await expect.element(details.getByRole('heading', { name, exact: true })).toBeVisible()
    expect(getCard).toHaveBeenCalledTimes(3)
    expect(getCard).toHaveBeenLastCalledWith({
      params: { agent_id: TEST_AGENT_ID, kind: target.kind, target_id: target.id },
    })
  },
)

// spec: agent-v2-authoring/access-to-an-agent-card-is-denied
it('distinguishes denied access from a transient failure without offering Retry', async () => {
  fake.console.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.mockRejectedValueOnce(
    apiError({ status: 403, message: 'Forbidden' }),
  )
  await setup(candidates)
  await page.getByRole('listitem').getByText(publishedAgent.name, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect.element(details.getByText('No access')).toBeVisible()
  await expect.element(details.getByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
})

it('offers replacement and shows the published Dify card and version side by side', async () => {
  await page.viewport(1315, 873)
  const { picker, onReplace } = await setup(candidates)
  const row = page.getByRole('listitem').filter({ hasText: publishedAgent.name })
  await row.hover()
  const select = row.getByRole('button', { name: 'Select agent', exact: true })
  await expect.element(select).toBeVisible()
  await select.click()
  await expect.element(picker).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()

  await row.getByRole('button', { name: publishedAgent.name, exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  const about = details.getByRole('heading', { name: 'About this agent', exact: true })
  const version = details.getByRole('heading', { name: 'Published version', exact: true })
  await expect.element(about).toBeVisible()
  await expect.element(version).toBeVisible()
  await expect.element(details.getByText('Default input formats', { exact: true })).toBeVisible()
  await expect.element(details.getByText('Default output formats', { exact: true })).toBeVisible()
  await expect
    .element(details.getByRole('button', { name: 'Example requests' }))
    .not.toBeInTheDocument()
  const aboutBounds = about.element().getBoundingClientRect()
  const versionBounds = version.element().getBoundingClientRect()
  expect(versionBounds.left).toBeGreaterThan(aboutBounds.right)
  expect(versionBounds.top).toBeLessThan(aboutBounds.bottom)
  await expect
    .element(details.getByText(publishedCard.card.description, { exact: true }))
    .toBeVisible()
  await expect
    .element(details.getByRole('button', { name: 'Source research', exact: true }))
    .toBeVisible()
  await expect.element(details.getByText('v7', { exact: true })).toBeVisible()
  await expect.element(details.getByText('Nov 12, 2026', { exact: true })).toBeVisible()
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents', exact: true }))
    .toHaveAttribute('href', `/agents/${publishedAgent.target.id}/configure`)
  await expect
    .element(details.getByText(unpublishedPrompt, { exact: true }))
    .not.toBeInTheDocument()
  expect(onReplace).not.toHaveBeenCalled()
})

it('shows the Dify card without an edit link when the target denies edit permission', async () => {
  fake.console.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.mockReturnValueOnce({
    ...publishedCard,
    can_edit: false,
  })
  await setup(candidates)
  await page.getByRole('listitem').getByText(publishedAgent.name, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect.element(details.getByRole('heading', { name: publishedAgent.name })).toBeVisible()
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents' }))
    .not.toBeInTheDocument()
})

it('keeps the external Agent Card and Published version side by side on a narrower desktop', async () => {
  await page.viewport(900, 873)
  await setup([{ agent_id: externalAgent.target.id, kind: externalAgent.target.kind }])
  await page.getByRole('listitem').getByText(externalAgent.name, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  const about = details.getByRole('heading', { name: 'About this agent', exact: true })
  const version = details.getByRole('heading', { name: 'Published version', exact: true })
  await expect.element(about).toBeVisible()
  expect(details.getByText('Published', { exact: true }).all()).toHaveLength(2)
  const aboutBounds = about.element().getBoundingClientRect()
  const versionBounds = version.element().getBoundingClientRect()
  expect(versionBounds.left).toBeGreaterThan(aboutBounds.right)
  expect(versionBounds.top).toBeLessThan(aboutBounds.bottom)
  await expect
    .element(details.getByRole('button', { name: 'Contract review', exact: true }))
    .toBeVisible()
  for (const [label, value] of Object.entries({ Version: '1.0.0', Published: '—' })) {
    const field = details.getByText(value, { exact: true })
    await expect.element(field).toBeVisible()
    const versionLabel = details.getByText(label, { exact: true }).last()
    const labelBounds = versionLabel.element().getBoundingClientRect()
    const fieldBounds = field.element().getBoundingClientRect()
    expect(fieldBounds.left).toBeGreaterThan(labelBounds.right)
    expect(fieldBounds.top).toBeCloseTo(labelBounds.top)
  }
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents', exact: true }))
    .toHaveAttribute('href', `/external-agent/${externalAgent.target.id}/overview`)
})

it('opens disconnected external Agent details separately from the replacement picker', async () => {
  const { picker, onReplace } = await setup([
    { agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind },
  ])
  const row = page.getByRole('listitem').filter({ hasText: disconnectedAgentName })
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await row.getByText(disconnectedAgentName, { exact: true }).click()
  await expect
    .element(details.getByRole('heading', { name: disconnectedAgentName, exact: true }))
    .toBeVisible()
  await expect.element(picker).not.toBeInTheDocument()

  await details.getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(details).not.toBeInTheDocument()
  await row.hover()
  await row.getByRole('button', { name: 'Select agent', exact: true }).click()
  await expect.element(picker).toBeVisible()
  await expect.element(details).not.toBeInTheDocument()
  expect(onReplace).not.toHaveBeenCalled()
})

it('recovers an external connection after a temporary service outage', async () => {
  fake.console.externalAgents.byAgentId.get.mockRejectedValueOnce(
    apiError({ status: 503, message: 'Service unavailable' }),
  )
  await setup([{ agent_id: externalAgent.target.id, kind: externalAgent.target.kind }], false)
  await page.getByRole('listitem').getByRole('button').first().click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await details.getByRole('button', { name: 'Retry' }).click()
  await expect
    .element(details.getByRole('heading', { name: externalAgent.name, exact: true }))
    .toBeVisible()
})

it('opens readable external Agent details without the parent reference status', async () => {
  await setup([{ agent_id: externalAgent.target.id, kind: externalAgent.target.kind }], false)
  const row = page.getByRole('listitem')
  const externalDetail = fake.console.externalAgents.byAgentId.get
  expect(externalDetail).not.toHaveBeenCalled()
  await row.getByRole('button').click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect
    .element(details.getByRole('heading', { name: externalAgent.name, exact: true }))
    .toBeVisible()
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents' }))
    .not.toBeInTheDocument()
  expect(externalDetail).toHaveBeenCalledWith({ params: { agent_id: externalAgent.target.id } })
  expect(fake.console.agent.byAgentId.composer.callAgents.references.get).not.toHaveBeenCalled()
})

it('shows an in-dialog status when a disconnected external Agent has no readable connection', async () => {
  fake.console.externalAgents.byAgentId.get.mockRejectedValue(
    apiError({ status: 404, message: 'Connection not found' }),
  )
  await setup([{ agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind }])
  await page.getByRole('listitem').getByText(disconnectedAgentName, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect
    .element(details.getByRole('status'))
    .toHaveTextContent('Agent details are unavailable. Check your access or select another agent.')
})

it('opens read-only details from a disabled row and keeps Remove a separate action', async () => {
  const { onRemove } = await setup(candidates)
  const row = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  await row.getByText('Disabled', { exact: true }).click()

  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect
    .element(details.getByRole('heading', { name: disabledAgentName, exact: true }))
    .toBeVisible()
  await expect.element(details.getByText('Disabled', { exact: true })).toBeVisible()
  await expect.element(details.getByText('About this agent')).not.toBeInTheDocument()
  await expect.element(details.getByRole('switch')).not.toBeInTheDocument()
  expect(onRemove).not.toHaveBeenCalled()

  await details.getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(details).not.toBeInTheDocument()
  await row.hover()
  await row.getByRole('button', { name: `Remove ${disabledAgentName}`, exact: true }).click()
  expect(onRemove).toHaveBeenCalledExactlyOnceWith({
    agent_id: disabledAgent.id,
    kind: disabledAgent.kind,
  })
  await expect.element(details).not.toBeInTheDocument()
})
