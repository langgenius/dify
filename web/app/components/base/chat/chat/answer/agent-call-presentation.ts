import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'

export function readTextField(value: unknown, key: string) {
  if (!value || typeof value !== 'object' || !(key in value)) return undefined
  const field = (value as Record<string, unknown>)[key]
  return typeof field === 'string' ? field : undefined
}

// Match the server's retained HTTPS paths. Uploaded icons use a separate signed URL.
export function retainedPath(value?: string | null) {
  if (
    !value ||
    value.length > 2048 ||
    !/^https:\/\/[^/]/i.test(value) ||
    /[\s\p{Cc}\\?#]|\[redacted\]/iu.test(value) ||
    !URL.canParse(value)
  )
    return undefined
  const url = new URL(value)
  return url.username || url.password ? undefined : value
}

export function callIcon(call: ConsoleCallLogDetail): AppIconProps['icon'] {
  const value = call.target_icon
  switch (value?.icon_type) {
    case 'emoji':
      return { icon_type: 'emoji', icon: value.icon, icon_background: value.icon_background }
    case 'image':
      return { icon_type: 'image', icon_url: value.icon_url }
    case 'link': {
      const icon = retainedPath(value.icon)
      return icon ? { icon_type: 'link', icon } : undefined
    }
    default:
      return undefined
  }
}
