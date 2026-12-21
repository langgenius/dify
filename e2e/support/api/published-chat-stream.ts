import type { Page, Response } from '@playwright/test'
import { createParser } from 'eventsource-parser'
import { z } from 'zod'

const chatEvent = z.looseObject({
  event: z.string(),
  answer: z.string().optional(),
  data: z.looseObject({ status: z.string().optional() }).optional(),
})

/** Observe the browser's real chat request; never replace or buffer its response delivery. */
export function observePublishedChatResponse(page: Page) {
  const capture: { response?: Response } = {}
  const listener = (response: Response) => {
    if (
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname.endsWith('/api/chat-messages')
    )
      capture.response = response
  }
  page.on('response', listener)
  return {
    capture,
    stop: () => {
      page.off('response', listener)
    },
  }
}

/** Decode a completed visitor SSE transcript, retaining terminal events and errors in order. */
export function parsePublishedChatStream(body: string) {
  const events: z.infer<typeof chatEvent>[] = []
  const parser = createParser({
    onEvent: (message) => events.push(chatEvent.parse(JSON.parse(message.data))),
    onError: (error) => {
      throw error
    },
  })
  parser.feed(body)
  parser.reset({ consume: true })
  return events
}
