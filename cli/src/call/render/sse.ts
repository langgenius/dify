import type { Renderer } from './index'
import type { IOService } from '@/plugins/io'
import { exitCodeFor, finishFold, foldEvent, newFoldResult } from '@/call/fold'
import { parseSSE } from '@/call/sse'
import { normalizeDifyStream } from '@/call/sse-dify'
import { isBrokenPipe } from '@/errors/envelope'
import { errorMessage } from '@/errors/message'
import { isRecord } from '@/util/is-record'

const dec = new TextDecoder()
const STREAM_ENDED_EARLY_PREFIX = 'stream ended early: '

function parseEventData(data: string): Record<string, unknown> {
  try {
    const obj = JSON.parse(data) as unknown
    return isRecord(obj) ? obj : {}
  } catch {
    return {}
  }
}

function matchesOnly(name: string, only: readonly string[] | undefined): boolean {
  return only === undefined || only.length === 0 || only.includes(name)
}

// Only an interrupted response should produce a partial result. Let stdout
// failures reach the same error handler used by the other renderers.
async function* readEvents(body: ReadableStream<Uint8Array>, io: IOService) {
  try {
    yield* normalizeDifyStream(parseSSE(body))
  } catch (err) {
    if (isBrokenPipe(err)) throw err
    io.notice(`${STREAM_ENDED_EARLY_PREFIX}${errorMessage(err)}`)
  }
}

export const sseRenderer: Renderer = async (res, io, options) => {
  const result = newFoldResult()
  const stream = options.stream ?? false

  if (res.body !== null) {
    for await (const ev of readEvents(res.body, io)) {
      const data = dec.decode(ev.data)
      foldEvent(result, ev.name, parseEventData(data))
      // SSE joins multiple data fields with newlines. Keep each JSON event on one line.
      if (stream && matchesOnly(ev.name, options.only))
        await io.raw(`${data.replaceAll('\n', ' ')}\n`)
    }
  }

  if (!stream) await io.document(finishFold(result))
  return exitCodeFor(result)
}
