import type { LLMock } from '@copilotkit/aimock'
import { once } from 'node:events'
import { createServer } from 'node:http'
import { buffer } from 'node:stream/consumers'
import { EventSourceParserStream } from 'eventsource-parser/stream'
import { z } from 'zod'

const modelChunk = z.object({
  choices: z.array(z.object({ delta: z.object({ content: z.string().nullish() }) })),
})

/** Gate the external model transport, leaving Dify, its plugin, and Graphon streams untouched. */
export async function startGatedModel(upstream: LLMock) {
  const gates = [0, 1, 2].map((round) => {
    let release = () => {}
    const completion = new Promise<void>((resolve) => {
      release = resolve
    })
    return { round, entered: false, returned: false, completion, release }
  })
  const errors: string[] = []
  const requests = new Set<AbortController>()
  let closing = false
  const server = createServer((request, response) => {
    const controller = new AbortController()
    requests.add(controller)
    response.on('close', () => controller.abort())
    const forward = async () => {
      const result = await fetch(`http://127.0.0.1:${upstream.port}${request.url}`, {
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
        response.write(`data: ${message.data}\n\n`)
        if (message.data !== '[DONE]') {
          const parsed = modelChunk.safeParse(JSON.parse(message.data))
          const content = parsed.success ? parsed.data.choices[0]?.delta.content : undefined
          const gate = gates.find((candidate) => content === `round-${candidate.round}`)
          if (gate) {
            if (gate.entered) throw new Error(`Producer round ${gate.round} was invoked twice.`)
            gate.entered = true
            // The first content frame has reached the model plugin. The tail and terminal
            // frames cannot cross this boundary until the browser has displayed that token.
            await gate.completion
            gate.returned = true
          }
        }
      }
      response.end()
    }
    void forward()
      .catch((error: unknown) => {
        if (!closing) errors.push(String(error))
        response.destroy()
      })
      .finally(() => requests.delete(controller))
  })
  server.listen(0, '0.0.0.0')
  await once(server, 'listening')
  const address = server.address()
  if (!address || typeof address === 'string')
    throw new Error('The gated model has no TCP address.')
  return {
    gates,
    errors,
    endpointURL: `http://${process.env.E2E_FAKE_MODEL_PLUGIN_HOST || 'host.docker.internal'}:${address.port}/v1`,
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
