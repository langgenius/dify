import type { HarnessProfile } from '../../agent-v2/support/harness-profile.ts'
import type { DifyWorld } from '../../support/world.ts'
import { Given, Then, When } from '@cucumber/cucumber'
import { fakeModel, getFakeModelServer } from '../../../support/fake-model.ts'
import {
  createAgentSoulConfigWithModel,
  normalAgentSoulConfig,
} from '../../agent-v2/support/agent-soul.ts'
import { createConfiguredTestAgent } from '../../agent-v2/support/agent.ts'
import {
  expectMinimalHarnessWarning,
  expectModelToolSurface,
  expectPersistedHarnessProfile,
  expectSelectedHarnessProfile,
  expectTurnStatusReceipt,
  selectHarnessProfile,
} from '../../agent-v2/support/harness-profile.ts'
import { getCurrentAgentId } from './configure-helpers.ts'

Given(
  'an Agent v2 test agent using the fake model has been created via API',
  async function (this: DifyWorld) {
    const agent = await createConfiguredTestAgent(this.getConsoleClient(), {
      agentSoul: createAgentSoulConfigWithModel(normalAgentSoulConfig, fakeModel),
    })
    this.createdAgentIds.push(agent.id)
    this.lastCreatedAgentName = agent.name
    this.lastCreatedAgentRole = agent.role ?? undefined

    // The fake model outlives a scenario, so scope its request journal to this run.
    const server = await getFakeModelServer()
    server.clearRequests()
  },
)

When(
  'I switch the Agent v2 harness profile to {string}',
  async function (this: DifyWorld, profile: string) {
    await selectHarnessProfile(this.getPage(), profile.toLowerCase() as HarnessProfile)
  },
)

Then('I should see the Agent v2 minimal harness warning', async function (this: DifyWorld) {
  await expectMinimalHarnessWarning(this.getPage())
})

Then(
  'the saved Agent v2 harness profile should be {string}',
  async function (this: DifyWorld, profile: string) {
    const expected = profile.toLowerCase() as HarnessProfile
    await expectPersistedHarnessProfile(this, getCurrentAgentId(this), expected)
    await expectSelectedHarnessProfile(this.getPage(), expected)
  },
)

Then('the Agent v2 model request should offer only the {string} tool', async (toolName: string) => {
  await expectModelToolSurface(toolName)
})

Then('the Agent v2 model request should carry a per-turn status receipt', async () => {
  await expectTurnStatusReceipt()
})
