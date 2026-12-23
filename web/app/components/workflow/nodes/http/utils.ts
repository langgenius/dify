import type { BodyPayload, HttpNodeType } from './types'
import { AuthorizationType, BodyPayloadValueType, BodyType, Method } from './types'

// A public watch share link serves the interactive dashboard. Only offer
// the same-origin JSON representation for a literal, uncredentialed GET.
export const getWatchFeedUrl = (request: HttpNodeType): string | undefined => {
  if (request.method !== Method.get || request.authorization?.type !== AuthorizationType.none
    || request.headers || request.params || request.body?.type !== BodyType.none || request.ssl_verify === false)
    return undefined

  const watch = /^https:\/\/tools\.tensorust\.com\/research-watches\?id=(us-software-jobs|nasa-posts|w-[a-f0-9]{32})(?:&channel=[a-z0-9-]{1,48})?$/.exec(request.url)
  return watch ? `https://tools.tensorust.com/watches/${watch[1]}?format=json` : undefined
}

export const transformToBodyPayload = (old: string, hasKey: boolean): BodyPayload => {
  if (!hasKey) {
    return [
      {
        type: BodyPayloadValueType.text,
        value: old,
      },
    ]
  }
  const bodyPayload = old.split('\n').map((item) => {
    const [key, ...others] = item.split(':')
    return {
      key: key || '',
      type: BodyPayloadValueType.text,
      value: others.join(':'),
    }
  })
  return bodyPayload
}
