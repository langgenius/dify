import type { SpeechToTextTarget } from './types'
import { audioToText } from '@/service/share'

export async function transcribeAudio(
  target: SpeechToTextTarget,
  file: File,
  signal?: AbortSignal,
): Promise<{ text: string }> {
  if (target.type === 'agent' || target.type === 'consoleApp') {
    const { transcribeConsoleAudio } = await import('./console-api')
    return transcribeConsoleAudio(target, file, signal)
  }

  return audioToText(target.appSourceType, target.appId, file, signal)
}
