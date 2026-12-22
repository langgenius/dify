import { once } from 'node:events'
import { createServer } from 'node:http'
import { describe, expect, it } from 'vite-plus/test'
import { roundFirstToken, startGatedModel } from '../support/gated-model.ts'

async function startStubSseUpstream(holdAfterDoneMs = 0) {
  let releaseHold = () => {}
  const server = createServer((_request, response) => {
    response.writeHead(200, { 'content-type': 'text/event-stream' })
    const frame = (content: string) =>
      `data: ${JSON.stringify({ choices: [{ delta: { content } }] })}\n\n`
    response.write(frame(roundFirstToken(0)))
    response.write(frame(' tail'))
    response.write('data: [DONE]\n\n')
    if (holdAfterDoneMs > 0) {
      const timer = setTimeout(() => response.end(), holdAfterDoneMs)
      releaseHold = () => {
        clearTimeout(timer)
        if (!response.writableEnded) response.end()
      }
      response.on('close', () => clearTimeout(timer))
      return
    }
    response.end()
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('Stub upstream has no TCP address.')
  return {
    port: address.port,
    stop: async () => {
      releaseHold()
      const stopped = new Promise<void>((resolve, reject) => {
        server.close((error) => (error ? reject(error) : resolve()))
      })
      server.closeAllConnections()
      await stopped
    },
  }
}

describe('startGatedModel', () => {
  it('holds the first token until released and ignores a client close right after [DONE]', async () => {
    const upstream = await startStubSseUpstream(500)
    const model = await startGatedModel(upstream)
    try {
      const port = new URL(model.endpointURL).port
      const response = await fetch(`http://127.0.0.1:${port}/v1/chat/completions`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: '{}',
      })
      expect(response.status).toBe(200)
      const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader()
      expect(reader).toBeDefined()
      if (!reader) return

      const first = await reader.read()
      expect(first.value).toContain(roundFirstToken(0))
      expect(model.gates[0]?.entered).toBe(true)
      expect(model.errors).toEqual([])

      model.gates[0]?.release()

      let rest = ''
      while (!rest.includes('[DONE]')) {
        const next = await reader.read()
        if (next.done) break
        rest += next.value
      }
      // Close the client side immediately after seeing [DONE] while upstream is still open.
      await reader.cancel()
      await new Promise((resolve) => setTimeout(resolve, 50))

      expect(rest).toContain(' tail')
      expect(rest).toContain('[DONE]')
      expect(model.errors).toEqual([])
    } finally {
      await model.stop()
      await upstream.stop()
    }
  })

  it('aborts a gated request and records an error when the client disconnects early', async () => {
    const upstream = await startStubSseUpstream(0)
    const model = await startGatedModel(upstream)
    try {
      const port = new URL(model.endpointURL).port
      const clientAbort = new AbortController()
      const response = await fetch(`http://127.0.0.1:${port}/v1/chat/completions`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: '{}',
        signal: clientAbort.signal,
      })
      const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader()
      expect(reader).toBeDefined()
      if (!reader) return

      const first = await reader.read()
      expect(first.value).toContain(roundFirstToken(0))
      expect(model.gates[0]?.entered).toBe(true)

      clientAbort.abort()
      await reader.cancel().catch(() => undefined)

      const deadline = Date.now() + 2_000
      while (model.errors.length === 0 && Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 20))
      }
      expect(model.errors.length).toBeGreaterThan(0)
    } finally {
      await model.stop()
      await upstream.stop()
    }
  })
})
