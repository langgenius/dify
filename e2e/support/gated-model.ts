import type { LLMock } from '@copilotkit/aimock'
import { once } from 'node:events'
import { createServer } from 'node:http'
import { buffer } from 'node:stream/consumers'
import { EventSourceParserStream } from 'eventsource-parser/stream'
import { z } from 'zod'
import { fakeModelHostForPlugins, fakeModelListenHost } from './fake-model.ts'

const modelChunk = z.object({
  choices: z.array(z.object({ delta: z.object({ content: z.string().nullish() }) })),
})

export const roundFirstToken = (round: number) => `round-${round}`

const resolveUpstreamHost = (listenHost: string) => {
  if (listenHost === '0.0.0.0') return '127.0.0.1'
  if (listenHost === '::') return '[::1]'
  return listenHost.includes(':') && !listenHost.startsWith('[') ? `[${listenHost}]` : listenHost
}

const waitForGate = (completion: Promise<void>, signal: AbortSignal) => {
  const abortError = () =>
    signal.reason instanceof Error
      ? signal.reason
      : new Error('Client disconnected while waiting at model gate.')
  if (signal.aborted) return Promise.reject(abortError())
  let onAbort = () => {}
  const aborted = new Promise<never>((_resolve, reject) => {
    onAbort = () => {
      reject(abortError())
    }
    signal.addEventListener('abort', onAbort, { once: true })
  })
  return Promise.race([completion, aborted]).finally(() => {
    signal.removeEventListener('abort', onAbort)
  })
}

/** Gate the external model transport, leaving Dify, its plugin, and Graphon streams untouched. */
export async function startGatedModel(upstream: Pick<LLMock, 'port'>) {
  const gates = [0, 1, 2].map((round) => {
    let release = () => {}
    const completion = new Promise<void>((resolve) => {
      release = resolve
    })
    return { round, entered: false, completion, release }
  })
  const errors: string[] = []
  const requests = new Set<AbortController>()
  let closing = false
  const upstreamHost = resolveUpstreamHost(fakeModelListenHost)
  const server = createServer((request, response) => {
    const controller = new AbortController()
    requests.add(controller)
    response.on('close', () => {
      if (!response.writableEnded) controller.abort()
    })
    const forward = async () => {
      const result = await fetch(`http://${upstreamHost}:${upstream.port}${request.url}`, {
        method: request.method,
        headers: { 'content-type': 'application/json' },
        body: await buffer(request),
        signal: controller.signal,
      })
      response.writeHead(result.status, {
        'content-type': result.headers.get('content-type') ?? 'application/json',
      })
      if (!result.headers.get('content-type')?.includes('text/event-stream')) {
        response.end(await result.text())
        return
      }
      if (!result.body) throw new Error('The scripted model returned no SSE body.')
      const stream = result.body
        .pipeThrough(new TextDecoderStream())
        .pipeThrough(
          new EventSourceParserStream({ maxBufferSize: 1_048_576, onError: 'terminate' }),
        )
      for await (const message of stream) {
        if (message.data === '[DONE]') {
          response.end('data: [DONE]\n\n')
          break
        }
        response.write(`data: ${message.data}\n\n`)
        const parsed = modelChunk.safeParse(JSON.parse(message.data))
        const content = parsed.success ? parsed.data.choices[0]?.delta.content : undefined
        const gate = gates.find((candidate) => content === roundFirstToken(candidate.round))
        if (gate) {
          if (gate.entered) throw new Error(`Producer round ${gate.round} was invoked twice.`)
          gate.entered = true
          // The first content frame has reached the model plugin. The tail and terminal
          // frames cannot cross this boundary until the browser has displayed that token.
          await waitForGate(gate.completion, controller.signal)
        }
      }
      if (!response.writableEnded && !response.destroyed) response.end()
    }
    void forward()
      .catch((error: unknown) => {
        if (!closing) errors.push(String(error))
        response.destroy()
      })
      .finally(() => requests.delete(controller))
  })
  server.listen(0, fakeModelListenHost)
  await once(server, 'listening')
  const address = server.address()
  if (!address || typeof address === 'string')
    throw new Error('The gated model has no TCP address.')
  return {
    gates,
    errors,
    endpointURL: `http://${fakeModelHostForPlugins}:${address.port}/v1`,
    stop: async () => {
      closing = true
      gates.forEach((gate) => gate.release())
      requests.forEach((controller) => controller.abort())
      const stopped = new Promise<void>((resolve, reject) => {
        server.close((error) => (error ? reject(error) : resolve()))
      })
      server.closeAllConnections()
      await stopped
    },
  }
}
