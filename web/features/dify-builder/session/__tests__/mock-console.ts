import type { ConsoleClient } from '@/service/console'
import { createConsoleQuery } from '@/test/console/create-console-query'

const noop = () => Promise.resolve(undefined)

export function createMockBuilderConsole(
  actual: typeof import('@/service/console'),
  sessions: {
    post?: unknown
    bySessionId?: Record<string, unknown>
  },
) {
  const defaultBySessionId = {
    get: noop,
    conversation: { get: noop },
    stream: { get: noop },
    actions: { post: noop },
    messages: { post: noop },
    clear: { post: noop },
    abandon: { post: noop },
    fixIntents: { get: noop, post: noop },
    stop: { post: noop },
    resume: { post: noop },
  }
  const difyBuilder = {
    knowledgeBases: actual.consoleClient.difyBuilder.knowledgeBases,
    sessions: {
      post: noop,
      ...sessions,
      bySessionId: {
        ...defaultBySessionId,
        ...sessions.bySessionId,
      },
    },
  }
  const consoleClient = new Proxy(actual.consoleClient, {
    get(target, prop, receiver) {
      if (prop === 'difyBuilder') return difyBuilder
      return Reflect.get(target, prop, receiver)
    },
  }) as unknown as ConsoleClient
  return {
    ...actual,
    consoleClient,
    consoleQuery: createConsoleQuery(consoleClient),
  }
}
