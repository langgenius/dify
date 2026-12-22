import type { SwaggerDocument } from './api-documents.ts'
import { isObject, operationMethods, segmentWords, toCamelCase } from './api-documents.ts'

export type EventStreamOperation = { method: string; operationId: string; path: string }

const routeWords = (routePath: string) =>
  routePath.split(/[/:]/).filter(Boolean).flatMap(segmentWords)

export const generatedOperationId = (method: string, routePath: string) => {
  const words = routeWords(routePath)
  return toCamelCase([method, ...(words.length > 0 ? words : ['root'])])
}

const isSuccessStatus = (status: string) => status === '2XX' || /^2\d\d$/.test(status)

/** Operations whose only success media is an event stream with a documented event type. */
export function getTypedEventStreamOperations(document: SwaggerDocument): EventStreamOperation[] {
  const operations: EventStreamOperation[] = []
  for (const [path, item] of Object.entries(document.paths ?? {})) {
    for (const [method, operation] of Object.entries(item)) {
      if (
        !operationMethods.has(method) ||
        !isObject(operation) ||
        typeof operation['x-dify-typed-event-stream-response'] !== 'string'
      )
        continue
      const media = Object.entries(isObject(operation.responses) ? operation.responses : {})
        .filter(([status]) => isSuccessStatus(status))
        .flatMap(([, response]) =>
          isObject(response) && isObject(response.content) ? Object.keys(response.content) : [],
        )
      if (!media.length || media.some((type) => type !== 'text/event-stream')) continue
      operations.push({ method, operationId: generatedOperationId(method, path), path })
    }
  }
  return operations.sort((left, right) => left.operationId.localeCompare(right.operationId))
}
