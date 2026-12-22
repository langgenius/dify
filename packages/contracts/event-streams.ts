import type { SwaggerDocument } from './api-documents.ts'
import { isObject, operationMethods } from './api-documents.ts'

const isSuccessStatus = (status: string) => status === '2XX' || /^2\d\d$/.test(status)

/** IDs of operations whose only success media is an event stream with a documented event type. */
export function typedEventStreamOperationIds(document: SwaggerDocument): string[] {
  const ids: string[] = []
  for (const item of Object.values(document.paths ?? {})) {
    for (const [method, operation] of Object.entries(item)) {
      if (
        !operationMethods.has(method) ||
        !isObject(operation) ||
        typeof operation.operationId !== 'string' ||
        typeof operation['x-dify-typed-event-stream-response'] !== 'string'
      )
        continue
      const media = Object.entries(isObject(operation.responses) ? operation.responses : {})
        .filter(([status]) => isSuccessStatus(status))
        .flatMap(([, response]) =>
          isObject(response) && isObject(response.content) ? Object.keys(response.content) : [],
        )
      if (media.length && media.every((type) => type === 'text/event-stream'))
        ids.push(operation.operationId)
    }
  }
  return ids
}
