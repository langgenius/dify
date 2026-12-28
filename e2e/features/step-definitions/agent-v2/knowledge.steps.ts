import type { Locator } from '@playwright/test'
import type { DifyWorld } from '../../support/world.ts'
import { Given, Then, When } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import {
  agentBuilderFixedInputs,
  agentBuilderPreseededResources,
} from '../../agent-v2/support/agent-builder-resources.ts'
import {
  createAgentSoulConfigWithKnowledgeDataset,
  normalAgentSoulConfig,
} from '../../agent-v2/support/agent-soul.ts'
import { createConfiguredTestAgent } from '../../agent-v2/support/agent.ts'
import { asArray, asRecord } from '../../agent-v2/support/fixtures/common.ts'
import { getCurrentAgentId } from './configure-helpers.ts'

const getPreseededKnowledgeBase = (world: DifyWorld) => {
  const resource =
    world.agentBuilder.fixtures.preseededResources[
      agentBuilderPreseededResources.agentKnowledgeBase
    ]
  if (!resource || resource.kind !== 'dataset') {
    throw new Error(
      `Preseeded dataset "${agentBuilderPreseededResources.agentKnowledgeBase}" is not available. Run the matching fixture setup step first.`,
    )
  }

  return resource
}

const getKnowledgeSection = (world: DifyWorld) =>
  world.getPage().getByRole('region', { name: 'Knowledge Retrieval' })

const getKnowledgeSets = async (world: DifyWorld, agentId: string) => {
  const draft = await world
    .getConsoleClient()
    .agent.byAgentId.composer.get({ params: { agent_id: agentId } })

  return asArray(asRecord(draft.agent_soul?.knowledge).sets)
}

const openNewKnowledgeRetrievalDialog = async (world: DifyWorld) => {
  const knowledgeSection = getKnowledgeSection(world)

  await expect(knowledgeSection).toBeVisible({ timeout: 30_000 })
  await knowledgeSection.getByRole('button', { name: 'Add knowledge retrieval' }).click()

  const dialog = world.getPage().getByRole('dialog', {
    exact: true,
    name: 'Knowledge Retrieval',
  })
  await expect(dialog).toBeVisible()

  return dialog
}

const openPreseededKnowledgeBaseSettings = async (world: DifyWorld, dialog: Locator) => {
  const knowledgeBase = getPreseededKnowledgeBase(world)
  const search = dialog.getByRole('searchbox')
  await expect(search).toBeVisible()
  const searchResponse = world.getPage().waitForResponse((response) => {
    const url = new URL(response.url())
    return (
      response.request().method() === 'GET' &&
      url.pathname.endsWith('/console/api/datasets') &&
      url.searchParams.get('keyword') === knowledgeBase.name
    )
  })
  await search.fill(knowledgeBase.name)
  await searchResponse
  const checkbox = dialog.getByRole('checkbox', { exact: true, name: knowledgeBase.name })
  await expect(checkbox).toBeVisible()
  await checkbox.click()
  await expect(checkbox).toBeChecked()
  await dialog.getByRole('button', { exact: true, name: `Settings ${knowledgeBase.name}` }).click()

  const settingsDialog = world.getPage().getByRole('dialog', {
    exact: true,
    name: knowledgeBase.name,
  })
  await expect(settingsDialog).toBeVisible()

  const retrievalName = settingsDialog.getByRole('textbox', {
    name: 'Knowledge retrieval name',
    exact: true,
  })
  await expect(retrievalName).toBeVisible()
  await retrievalName.fill('Retrieval 1')

  return settingsDialog
}

const openKnowledgeRetrievalSettings = async (world: DifyWorld, name: string) => {
  const knowledgeSection = getKnowledgeSection(world)

  await expect(knowledgeSection.getByText(name, { exact: true })).toBeVisible({ timeout: 30_000 })
  await knowledgeSection.getByText(name, { exact: true }).hover()
  await knowledgeSection
    .getByRole('button', {
      exact: true,
      name: `Edit ${name}`,
    })
    .click()

  const dialog = world.getPage().getByRole('dialog', {
    exact: true,
    name,
  })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('group', { name, exact: true })).toBeVisible()
  return dialog
}

const expectKnowledgeRetrievalDraft = async (
  world: DifyWorld,
  expected: {
    mode: 'generated_query' | 'user_query'
    value?: string
  },
) => {
  const agentId = getCurrentAgentId(world)
  const knowledgeBase = getPreseededKnowledgeBase(world)

  await expect
    .poll(
      async () => {
        const knowledgeSets = await getKnowledgeSets(world, agentId)
        const knowledgeSet = asRecord(knowledgeSets[0])
        const datasets = asArray(knowledgeSet.datasets)
        const query = asRecord(knowledgeSet.query)
        const retrieval = asRecord(knowledgeSet.retrieval)

        return {
          datasetNames: datasets.map((dataset) => asRecord(dataset).name),
          mode: query.mode,
          name: knowledgeSet.name,
          retrievalMode: retrieval.mode,
          value: query.value ?? undefined,
        }
      },
      { timeout: 30_000 },
    )
    .toEqual({
      datasetNames: expect.arrayContaining([knowledgeBase.name]),
      mode: expected.mode,
      name: 'Retrieval 1',
      retrievalMode: 'multiple',
      value: expected.value,
    })
}

Given(
  'a knowledge-backed Agent v2 test agent has been created via API',
  async function (this: DifyWorld) {
    const knowledgeBase = getPreseededKnowledgeBase(this)
    const agent = await createConfiguredTestAgent(this.getConsoleClient(), {
      agentSoul: createAgentSoulConfigWithKnowledgeDataset(normalAgentSoulConfig, {
        id: knowledgeBase.id,
        name: knowledgeBase.name,
      }),
    })

    this.createdAgentIds.push(agent.id)
    this.lastCreatedAgentName = agent.name
    this.lastCreatedAgentRole = agent.role ?? undefined
  },
)

When(
  'I add the Agent Builder knowledge base as an Agent decide Knowledge Retrieval',
  async function (this: DifyWorld) {
    const dialog = await openNewKnowledgeRetrievalDialog(this)
    const settingsDialog = await openPreseededKnowledgeBaseSettings(this, dialog)

    await expect(settingsDialog.getByRole('radio', { name: 'Agent decide' })).toBeChecked()
    await expect(
      settingsDialog
        .getByRole('listitem')
        .getByText(getPreseededKnowledgeBase(this).name, { exact: true }),
    ).toBeVisible()
    await settingsDialog.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(settingsDialog).toBeHidden()
    await dialog.getByRole('button', { name: 'Add', exact: true }).click()
    await expect(dialog).toBeHidden()
  },
)

When(
  'I add the Agent Builder knowledge base as a Custom query Knowledge Retrieval',
  async function (this: DifyWorld) {
    const dialog = await openNewKnowledgeRetrievalDialog(this)
    const settingsDialog = await openPreseededKnowledgeBaseSettings(this, dialog)

    await settingsDialog.getByRole('radio', { name: 'Custom query' }).click()
    const customQuery = settingsDialog.getByRole('textbox', { name: 'Custom query text' })
    await expect(customQuery).toBeVisible()
    await customQuery.fill(agentBuilderFixedInputs.customKnowledgeQuery)
    await expect(
      settingsDialog
        .getByRole('listitem')
        .getByText(getPreseededKnowledgeBase(this).name, { exact: true }),
    ).toBeVisible()
    await settingsDialog.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(settingsDialog).toBeHidden()
    await dialog.getByRole('button', { name: 'Add', exact: true }).click()
    await expect(dialog).toBeHidden()
  },
)

Then(
  'I should see the Agent v2 Knowledge Retrieval {string}',
  async function (this: DifyWorld, name: string) {
    const knowledgeSection = getKnowledgeSection(this)

    await expect(knowledgeSection).toBeVisible({ timeout: 30_000 })
    await expect(knowledgeSection.getByText(name, { exact: true })).toBeVisible()
  },
)

Then(
  'the Agent v2 Agent decide Knowledge Retrieval should be saved in the Agent v2 draft',
  async function (this: DifyWorld) {
    await expectKnowledgeRetrievalDraft(this, {
      mode: 'generated_query',
    })
  },
)

Then(
  'the Agent v2 Custom query Knowledge Retrieval should be saved in the Agent v2 draft',
  async function (this: DifyWorld) {
    await expectKnowledgeRetrievalDraft(this, {
      mode: 'user_query',
      value: agentBuilderFixedInputs.customKnowledgeQuery,
    })
  },
)

Then(
  'I should see the Agent v2 Agent decide Knowledge Retrieval settings',
  async function (this: DifyWorld) {
    const dialog = await openKnowledgeRetrievalSettings(this, 'Retrieval 1')

    await expect(dialog.getByRole('radio', { name: 'Agent decide' })).toBeChecked()
    await expect(
      dialog
        .getByRole('group', { name: 'Retrieval 1', exact: true })
        .getByText(getPreseededKnowledgeBase(this).name, { exact: true }),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(dialog).toBeHidden()
  },
)

Then(
  'I should see the Agent v2 Custom query Knowledge Retrieval settings',
  async function (this: DifyWorld) {
    const dialog = await openKnowledgeRetrievalSettings(this, 'Retrieval 1')

    await expect(dialog.getByRole('radio', { name: 'Custom query' })).toBeChecked()
    await expect(dialog.getByRole('textbox', { name: 'Custom query text' })).toHaveValue(
      agentBuilderFixedInputs.customKnowledgeQuery,
    )
    await expect(
      dialog
        .getByRole('group', { name: 'Retrieval 1', exact: true })
        .getByText(getPreseededKnowledgeBase(this).name, { exact: true }),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(dialog).toBeHidden()
  },
)

When(
  'I remove the Agent v2 Knowledge Retrieval {string}',
  async function (this: DifyWorld, name: string) {
    const knowledgeSection = getKnowledgeSection(this)

    await expect(knowledgeSection).toBeVisible({ timeout: 30_000 })
    await knowledgeSection.getByText(name, { exact: true }).hover()
    await knowledgeSection
      .getByRole('button', {
        exact: true,
        name: `Remove ${name}`,
      })
      .click()
  },
)

Then(
  'the Agent v2 draft should no longer reference the Agent Builder knowledge base',
  async function (this: DifyWorld) {
    const agentId = getCurrentAgentId(this)
    const knowledgeBase = getPreseededKnowledgeBase(this)

    await expect
      .poll(
        async () => {
          const knowledgeSets = await getKnowledgeSets(this, agentId)

          return knowledgeSets.some((set) =>
            asArray(asRecord(set).datasets).some((dataset) => {
              const record = asRecord(dataset)

              return record.id === knowledgeBase.id || record.name === knowledgeBase.name
            }),
          )
        },
        { timeout: 30_000 },
      )
      .toBe(false)
  },
)

Then(
  'I should not see the Agent v2 Knowledge Retrieval {string}',
  async function (this: DifyWorld, name: string) {
    const knowledgeSection = getKnowledgeSection(this)

    await expect(knowledgeSection).toBeVisible({ timeout: 30_000 })
    await expect(knowledgeSection.getByText(name, { exact: true })).not.toBeVisible()
  },
)
