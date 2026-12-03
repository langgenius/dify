import type {
  BuilderCopy,
  BuilderTextParts,
} from '@dify/contracts/api/console/dify-builder/types.gen'
import type { TFunction } from 'i18next'
import { keyFromSelector } from 'i18next'
import { builderSceneKeys } from './scene-keys'

const RESERVED_I18NEXT_OPTIONS = new Set([
  'defaultValue',
  'fallbackLng',
  'joinArrays',
  'lng',
  'lngs',
  'ns',
  'returnDetails',
  'returnObjects',
])

const sanitizeParams = (params?: Record<string, unknown>) => {
  if (!params) return undefined
  const safe: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(params)) {
    if (!RESERVED_I18NEXT_OPTIONS.has(key)) safe[key] = value
  }
  return safe
}

export type BuilderText = string | BuilderCopy | BuilderTextParts
export const resolveBuilderText = (
  text: BuilderText | null | undefined,
  t: TFunction<['difyBuilder']>,
): string => {
  if (text == null) return ''
  if (typeof text === 'string') return text
  if ('parts' in text) return text.parts.map((part) => resolveBuilderText(part, t)).join('')
  if (!Object.hasOwn(builderSceneKeys, text.id)) return text.id
  return t(
    keyFromSelector<['difyBuilder']>(($) => $[builderSceneKeys[text.id]]),
    { ...sanitizeParams(text.params), ns: 'difyBuilder' },
  )
}
