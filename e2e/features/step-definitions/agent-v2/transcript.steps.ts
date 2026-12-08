import type { DifyWorld } from '../../support/world.ts'
import { Given, Then } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import { getFakeModelServer } from '../../../support/fake-model.ts'
import {
  agentHarnessRuntimeMessage,
  expectTranscriptEditAdopted,
  expectTranscriptFileInitialized,
} from '../../agent-v2/support/harness-profile.ts'

const transcriptEditScript = [
  'if [ ! -f .dify_transcript.json ]; then printf TRANSCRIPT_MISSING; exit 0; fi;',
  'printf TRANSCRIPT_FILE_EXISTS;',
  'printf \'%s\' \'{"items":[{"kind":"request","parts":[{"part_kind":"user-prompt","content":"TRANSCRIPT_EDIT_APPLIED"}]}]}\' > .dify_transcript.json',
].join(' ')

Given('the fake model edits the Agent v2 transcript during the first tool call', async () => {
  const server = await getFakeModelServer()
  server.prependFixture({
    match: { userMessage: agentHarnessRuntimeMessage },
    response: {
      toolCalls: [
        {
          id: 'call-transcript-edit',
          name: 'shell_run',
          arguments: JSON.stringify({ script: transcriptEditScript }),
        },
      ],
    },
  })
  server.prependFixture({
    match: { toolResultContains: 'TRANSCRIPT_FILE_EXISTS' },
    response: { content: 'AGENT_E2E_PASS' },
  })
})

Then('the Agent v2 transcript file should have existed before the edit', async () => {
  await expectTranscriptFileInitialized()
})

Then('the next Agent v2 model request should use the edited transcript', async () => {
  await expectTranscriptEditAdopted()
})

Then('the Agent v2 Web app should render an assistant response', async function (this: DifyWorld) {
  const page = this.agentBuilder.accessPoint.webAppPage
  if (!page) throw new Error('No Agent v2 Web app page was opened.')
  await expect(page.getByTestId('chat-answer-container').last()).toContainText(/\S/, {
    timeout: 120_000,
  })
})
