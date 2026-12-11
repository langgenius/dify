import type { DifyWorld } from '../../support/world.ts'
import { Given, Then, When } from '@cucumber/cucumber'
import { zPostAgentByAgentIdCopyResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { expect } from '@playwright/test'
import { createE2EResourceName } from '../../../support/naming.ts'
import {
  agentBuilderExpectedTokens,
  agentBuilderFixedInputs,
  agentBuilderPreseededResources,
} from '../../agent-v2/support/agent-builder-resources.ts'
import { normalAgentPrompt } from '../../agent-v2/support/agent-soul.ts'
import { asArray, asRecord, asString } from '../../agent-v2/support/fixtures/common.ts'
import { agentBuilderTestMaterials } from '../../agent-v2/support/test-materials.ts'
import {
  expectProviderToolActionVisible,
  getCurrentAgentId,
  getPreseededAgent,
  openAgentKnowledgeRetrievalDialog,
} from './configure-helpers.ts'

const getComposerInheritanceSnapshot = async (world: DifyWorld, agentId: string) => {
  const draft = await world
    .getConsoleClient()
    .agent.byAgentId.composer.get({ params: { agent_id: agentId } })
  const soul = draft.agent_soul ?? {}
  const model = asRecord(soul.model)
  const prompt = asRecord(soul.prompt)
  const files = asArray(soul.config_files)
  const skills = asArray(soul.config_skills)
  const tools = asArray(asRecord(soul.tools).dify_tools)
  const knowledgeSets = asArray(asRecord(soul.knowledge).sets)

  return {
    activeConfigIsPublished: draft.active_config_is_published,
    fileNames: files
      .map((file) => asString(asRecord(file).name))
      .filter(Boolean)
      .sort(),
    knowledgeDatasetNames: knowledgeSets
      .flatMap((set) => asArray(asRecord(set).datasets))
      .map((dataset) => asString(asRecord(dataset).name))
      .filter(Boolean)
      .sort(),
    model: {
      name: asString(model.model),
      provider: asString(model.model_provider),
    },
    prompt: asString(prompt.system_prompt),
    skillNames: skills
      .map((skill) => asString(asRecord(skill).name))
      .filter(Boolean)
      .sort(),
    toolSignatures: tools
      .map((tool) => {
        const record = asRecord(tool)
        const provider =
          asString(record.provider_id) ||
          asString(record.provider) ||
          asString(record.plugin_id) ||
          asString(record.name)
        const toolName = asString(record.tool_name) || asString(record.name)

        return `${provider}/${toolName}`
      })
      .filter((signature) => signature !== '/')
      .sort(),
  }
}

Given(
  'the preseeded Agent v2 {string} has been published via API',
  async function (this: DifyWorld, agentName: string) {
    const agentId = getPreseededAgent(this, agentName).id
    await this.getConsoleClient().agent.byAgentId.publish.post({
      body: { version_note: 'E2E publish' },
      params: { agent_id: agentId },
    })
  },
)

async function duplicateAgentFromRoster(world: DifyWorld, agent: { id: string; name: string }) {
  const page = world.getPage()
  const copyName = createE2EResourceName('Agent', 'copy')

  await page.goto('/agents')
  const card = page.getByRole('listitem', { name: agent.name, exact: true })

  await expect(card).toBeVisible({ timeout: 30_000 })
  await card.hover()
  await card.getByLabel(`More actions for ${agent.name}`).click()
  await page.getByRole('menuitem', { name: 'Duplicate' }).click()

  const dialog = page.getByRole('dialog', { name: 'Duplicate agent' })
  await expect(dialog).toBeVisible()
  await dialog.getByRole('textbox', { name: /Name/ }).fill(copyName)

  const copyResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname.endsWith(`/console/api/agent/${agent.id}/copy`),
  )
  await dialog.getByRole('button', { exact: true, name: 'Duplicate' }).click()

  const copyResponse = await copyResponsePromise
  expect(copyResponse.status()).toBe(201)
  const copiedAgent = zPostAgentByAgentIdCopyResponse.parse(await copyResponse.json())
  if (!copiedAgent.id)
    throw new Error('Agent v2 duplicate response did not include a copied Agent ID.')

  world.createdAgentIds.push(copiedAgent.id)
  world.lastCreatedAgentName = copiedAgent.name
  world.lastCreatedAgentRole = copiedAgent.role ?? undefined

  await expect(dialog).toBeHidden()
  await expect(page.getByRole('listitem', { name: copyName, exact: true })).toBeVisible()
}

When(
  'I duplicate the preseeded Agent v2 {string} from the Agent Roster',
  async function (this: DifyWorld, agentName: string) {
    await duplicateAgentFromRoster(this, getPreseededAgent(this, agentName))
  },
)

When('I duplicate the configured Agent v2 from the Agent Roster', async function (this: DifyWorld) {
  const source = { id: getCurrentAgentId(this), name: this.lastCreatedAgentName }
  if (!source.name) throw new Error('Create a named Agent before duplicating it.')
  this.agentBuilder.lifecycle.sourceAgent = { id: source.id, name: source.name }
  await duplicateAgentFromRoster(this, { id: source.id, name: source.name })
})

Then(
  'the copied Agent v2 should start with an unpublished configuration',
  async function (this: DifyWorld) {
    const source = this.agentBuilder.lifecycle.sourceAgent
    if (!source) throw new Error('Duplicate an Agent before checking its publication state.')
    const client = this.getConsoleClient()
    const [original, copy] = await Promise.all([
      client.agent.byAgentId.composer.get({ params: { agent_id: source.id } }),
      client.agent.byAgentId.composer.get({ params: { agent_id: getCurrentAgentId(this) } }),
    ])
    expect(original.active_config_is_published).toBe(true)
    expect(copy.active_config_is_published).toBe(false)
    expect(copy.agent_soul?.prompt?.system_prompt).toBe(normalAgentPrompt)
  },
)

When('I reopen the original Agent v2 configuration', async function (this: DifyWorld) {
  const source = this.agentBuilder.lifecycle.sourceAgent
  if (!source) throw new Error('Duplicate an Agent before reopening the original.')
  await this.getPage().goto(`/agents/${source.id}/configure`)
  await expect(this.getPage().getByRole('heading', { name: 'Configure' })).toBeVisible()
})

Then('the original Agent v2 draft should remain unchanged', async function (this: DifyWorld) {
  const source = this.agentBuilder.lifecycle.sourceAgent
  if (!source) throw new Error('Duplicate an Agent before checking the original draft.')
  const draft = await this.getConsoleClient().agent.byAgentId.composer.get({
    params: { agent_id: source.id },
  })
  expect(draft.agent_soul?.prompt?.system_prompt).toBe(normalAgentPrompt)
})

Then('I should see the Agent v2 full-config fixture sections', async function (this: DifyWorld) {
  const page = this.getPage()
  const stableModel = this.agentBuilder.fixtures.stableModel
  if (!stableModel)
    throw new Error(
      'Stable chat model fixture setup must run before asserting the full-config Agent.',
    )

  await expect(page.getByRole('heading', { name: 'Configure' })).toBeVisible({ timeout: 30_000 })
  await expect(
    page.getByText(agentBuilderPreseededResources.fullConfigAgent, { exact: true }),
  ).toBeVisible()
  await expect(page.getByText(stableModel.name, { exact: true })).toBeVisible()

  const promptSection = page.getByRole('region', { name: 'Prompt' })
  await expect(promptSection).toBeVisible()
  await expect(promptSection).toContainText(agentBuilderExpectedTokens.agentReply)

  const skillsSection = page.getByRole('region', { name: 'Skills' })
  await expect(skillsSection).toBeVisible()
  await expect(
    skillsSection.getByRole('button', {
      exact: true,
      name: agentBuilderPreseededResources.summarySkill,
    }),
  ).toBeVisible()

  const filesSection = page.getByRole('region', { exact: true, name: 'Files' })
  await expect(filesSection).toBeVisible()
  await expect(
    filesSection.getByRole('button', {
      exact: true,
      name: agentBuilderTestMaterials.smallFile,
    }),
  ).toBeVisible()
  await expect(
    filesSection.getByRole('button', {
      exact: true,
      name: agentBuilderTestMaterials.specialFilename,
    }),
  ).toBeVisible()

  const toolsSection = page.getByRole('region', { name: 'Tools' })
  await expect(toolsSection).toBeVisible()
  await expectProviderToolActionVisible(
    toolsSection,
    agentBuilderPreseededResources.jsonReplaceTool,
  )

  const knowledgeSection = page.getByRole('region', { name: 'Knowledge Retrieval' })
  await expect(knowledgeSection).toBeVisible()
  await expect(knowledgeSection.getByText('Retrieval 1', { exact: true })).toBeVisible()

  const advancedSettings = page.getByRole('region', { name: 'Advanced Settings' })
  await expect(advancedSettings).toBeVisible()
  await expect(
    advancedSettings.getByText('For power users, such as environment variables.'),
  ).toBeVisible()
})

Then(
  'the duplicated Agent v2 should inherit the full-config fixture from {string} without inheriting its publication state',
  async function (this: DifyWorld, agentName: string) {
    const sourceAgent = getPreseededAgent(this, agentName)
    const duplicatedAgentId = getCurrentAgentId(this)
    const stableModel = this.agentBuilder.fixtures.stableModel
    if (!stableModel)
      throw new Error(
        'Stable chat model fixture setup must run before asserting the duplicated Agent.',
      )

    const client = this.getConsoleClient()
    const [duplicatedDetail, sourceSnapshot, duplicatedSnapshot] = await Promise.all([
      client.agent.byAgentId.get({ params: { agent_id: duplicatedAgentId } }),
      getComposerInheritanceSnapshot(this, sourceAgent.id),
      getComposerInheritanceSnapshot(this, duplicatedAgentId),
    ])

    expect(duplicatedDetail.id).toBe(duplicatedAgentId)
    expect(duplicatedDetail.name).toBe(this.lastCreatedAgentName)
    expect(sourceSnapshot.activeConfigIsPublished).toBe(true)
    expect(duplicatedSnapshot.activeConfigIsPublished).toBe(false)
    expect(duplicatedSnapshot.model).toEqual({
      name: stableModel.name,
      provider: stableModel.provider,
    })
    expect(duplicatedSnapshot.model).toEqual(sourceSnapshot.model)
    expect(duplicatedSnapshot.prompt).toBe(sourceSnapshot.prompt)
    expect(duplicatedSnapshot.fileNames).toEqual(
      expect.arrayContaining([
        agentBuilderTestMaterials.smallFile,
        agentBuilderTestMaterials.specialFilename,
      ]),
    )
    expect(duplicatedSnapshot.skillNames).toEqual(
      expect.arrayContaining([agentBuilderPreseededResources.summarySkill]),
    )
    expect(duplicatedSnapshot.skillNames).toEqual(sourceSnapshot.skillNames)
    expect(duplicatedSnapshot.toolSignatures).toEqual(sourceSnapshot.toolSignatures)
    expect(duplicatedSnapshot.knowledgeDatasetNames).toEqual(
      expect.arrayContaining([agentBuilderPreseededResources.agentKnowledgeBase]),
    )
  },
)

Then(
  'the preseeded Agent v2 {string} should still use the normal E2E prompt',
  async function (this: DifyWorld, agentName: string) {
    const sourceAgent = getPreseededAgent(this, agentName)

    await expect
      .poll(
        async () => {
          const draft = await this.getConsoleClient().agent.byAgentId.composer.get({
            params: { agent_id: sourceAgent.id },
          })

          return asString(asRecord(draft.agent_soul?.prompt).system_prompt)
        },
        { timeout: 30_000 },
      )
      .toBe(normalAgentPrompt)
  },
)

Then('I should see the Agent v2 tool state fixture tools', async function (this: DifyWorld) {
  const page = this.getPage()
  const toolsSection = page.getByRole('region', { name: 'Tools' })

  await expect(toolsSection).toBeVisible({ timeout: 30_000 })

  const {
    action: jsonReplaceAction,
    provider: jsonProvider,
    tool: jsonTool,
  } = await expectProviderToolActionVisible(
    toolsSection,
    agentBuilderPreseededResources.jsonReplaceTool,
  )
  await jsonReplaceAction.hover()
  await expect(
    toolsSection.getByRole('button', {
      exact: true,
      name: `Edit ${jsonTool.actionName}`,
    }),
  ).toBeVisible()
  await expect(
    toolsSection.getByRole('button', {
      exact: true,
      name: `Remove ${jsonTool.actionName}`,
    }),
  ).toBeVisible()

  const { provider: tavilyProvider } = await expectProviderToolActionVisible(
    toolsSection,
    agentBuilderPreseededResources.tavilySearchTool,
  )
  await expect(
    tavilyProvider.locator('..').getByRole('button', { exact: true, name: 'Not authorized' }),
  ).toBeVisible()
  await expect(
    jsonProvider.locator('..').getByRole('button', { exact: true, name: 'Not authorized' }),
  ).toHaveCount(0)
})

Then('I should see the Agent v2 dual retrieval fixture settings', async function (this: DifyWorld) {
  const page = this.getPage()
  const knowledgeSection = page.getByRole('region', { name: 'Knowledge Retrieval' })

  await expect(knowledgeSection).toBeVisible({ timeout: 30_000 })
  await expect(knowledgeSection.getByText('Retrieval 1', { exact: true })).toBeVisible()
  await expect(knowledgeSection.getByText('Retrieval 2', { exact: true })).toBeVisible()

  const firstDialog = await openAgentKnowledgeRetrievalDialog(knowledgeSection, 'Retrieval 1')
  const agentDecideSettings = firstDialog.getByRole('group', { name: 'Retrieval 1', exact: true })
  await expect(agentDecideSettings).toBeVisible()
  await expect(
    agentDecideSettings.getByText(agentBuilderPreseededResources.agentKnowledgeBase, {
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    agentDecideSettings.getByRole('radio', { exact: true, name: 'Agent decide' }),
  ).toBeChecked()
  await firstDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(firstDialog).toBeHidden()

  const secondDialog = await openAgentKnowledgeRetrievalDialog(knowledgeSection, 'Retrieval 2')
  const customQuerySettings = secondDialog.getByRole('group', { name: 'Retrieval 2', exact: true })
  await expect(customQuerySettings).toBeVisible()
  await expect(
    customQuerySettings.getByText(agentBuilderPreseededResources.agentKnowledgeBase, {
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    customQuerySettings.getByRole('radio', { exact: true, name: 'Custom query' }),
  ).toBeChecked()
  await expect(
    customQuerySettings.getByRole('textbox', { exact: true, name: 'Custom query text' }),
  ).toHaveValue(agentBuilderFixedInputs.customKnowledgeQuery)
  await secondDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(secondDialog).toBeHidden()
})
