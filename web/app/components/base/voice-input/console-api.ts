import type { SpeechToTextTarget } from './types'
import { consoleClient } from '@/service/console'

// Loaded on demand: Web App pages record audio without the Console client.
export function transcribeConsoleAudio(
  target: Extract<SpeechToTextTarget, { type: 'agent' | 'consoleApp' }>,
  file: File,
  signal?: AbortSignal,
): Promise<{ text: string }> {
  if (target.type === 'agent') {
    return consoleClient.agent.byAgentId.audioToText.post(
      {
        body: {
          draft_type: target.draftType,
          file,
        },
        params: {
          agent_id: target.agentId,
        },
      },
      { signal },
    )
  }
  return consoleClient.apps.byAppId.audioToText.post(
    {
      body: { file },
      params: { app_id: target.appId },
    },
    { signal },
  )
}
