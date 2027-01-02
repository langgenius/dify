// @vitest-environment node

import { consoleClient } from '@/service/console'
import { AppSourceType, textToAudioStream } from '@/service/share'

vi.mock('@/service/console', () => ({
  consoleClient: {
    agent: { byAgentId: { textToAudio: { post: vi.fn() } } },
  },
}))

describe('Agent text-to-audio transport', () => {
  beforeEach(() => {
    vi.mocked(consoleClient.agent.byAgentId.textToAudio.post).mockReset()
  })

  it('propagates failed synthesis to the player', async () => {
    const failure = new Error('No TTS model is configured')
    vi.mocked(consoleClient.agent.byAgentId.textToAudio.post).mockRejectedValue(failure)

    await expect(
      textToAudioStream('/agent/agent-1/text-to-audio', AppSourceType.installedApp, {
        text: 'Preview this voice',
        streaming: true,
      }),
    ).rejects.toBe(failure)
  })
})
