import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'

// The deployed call projection includes display fields ahead of the generated client.
// Narrow them here so older calls can still use their existing presentation.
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
  if (!('target_icon' in call)) return undefined
  const value = call.target_icon
  const icon = readTextField(value, 'icon')
  switch (readTextField(value, 'icon_type')) {
    case 'emoji':
      return { icon_type: 'emoji', icon, icon_background: readTextField(value, 'icon_background') }
    case 'image':
      return { icon_type: 'image', icon_url: readTextField(value, 'icon_url') }
    case 'link':
      return { icon_type: 'link', icon: retainedPath(icon) }
    default:
      return undefined
  }
}
