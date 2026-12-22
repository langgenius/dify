import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import type { LoroDoc, OpId } from 'loro-crdt'

const PROMPT_PATH = '/prompt/system_prompt'

const canonicalValue = (value: unknown): unknown => {
  if (Array.isArray(value)) return value.map(canonicalValue)
  if (value && typeof value === 'object')
    return Object.fromEntries(
      Object.keys(value)
        .sort()
        .map((key) => [key, canonicalValue((value as Record<string, unknown>)[key])]),
    )
  return value
}

const escapePath = (key: string) => key.replaceAll('~', '~0').replaceAll('/', '~1')

export function flattenConfig(value: unknown, path = '', result: Record<string, string> = {}) {
  if (path === PROMPT_PATH || value === undefined) return result
  const atomic = path === '/model' || /^\/(?:app_features|misc_legacy)\/[^/]+$/.test(path)
  if (
    !atomic &&
    value &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    Object.keys(value).length
  ) {
    for (const [key, child] of Object.entries(value))
      flattenConfig(child, `${path}/${escapePath(key)}`, result)
  } else if (path) {
    result[path] = JSON.stringify(canonicalValue(value))
  }
  return result
}

export function readConfig(doc: LoroDoc): AgentSoulConfig {
  const result: Record<string, unknown> = {}
  for (const [path, serialized] of doc.getMap('config').entries()) {
    if (typeof serialized !== 'string') continue
    const parts = path
      .slice(1)
      .split('/')
      .map((key) => key.replaceAll('~1', '/').replaceAll('~0', '~'))
    if (parts.some((part) => ['__proto__', 'prototype', 'constructor'].includes(part))) continue
    let parent = result
    for (const key of parts.slice(0, -1)) {
      if (!parent[key] || typeof parent[key] !== 'object' || Array.isArray(parent[key]))
        parent[key] = {}
      parent = parent[key] as Record<string, unknown>
    }
    parent[parts[parts.length - 1]!] = JSON.parse(serialized)
  }
  result.prompt = { ...(result.prompt as object), system_prompt: doc.getText('prompt').toString() }
  return result as AgentSoulConfig
}

/** Apply only fields changed by this editor; a stale whole composer never replaces remote fields. */
export function changeConfig(
  doc: LoroDoc,
  previous: AgentSoulConfig,
  next: AgentSoulConfig,
  promptBase?: OpId[],
) {
  const before = flattenConfig(previous)
  const after = flattenConfig(next)
  const config = doc.getMap('config')
  for (const path of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (before[path] === after[path]) continue
    if (after[path] === undefined) config.delete(path)
    else config.set(path, after[path]!)
  }
  const previousPrompt = previous.prompt?.system_prompt ?? ''
  const nextPrompt = next.prompt?.system_prompt ?? ''
  let promptFrontiers: OpId[] | undefined
  if (previousPrompt !== nextPrompt) {
    if (promptBase) {
      // A queued editor input must edit the text it displayed, preserving remote characters received meanwhile.
      const branch = doc.forkAt(promptBase)
      try {
        const from = branch.version()
        branch.getText('prompt').update(nextPrompt)
        branch.commit()
        promptFrontiers = branch.frontiers()
        doc.import(branch.export({ mode: 'update', from }))
      } finally {
        branch.free()
      }
    } else {
      doc.getText('prompt').update(nextPrompt)
    }
  }
  doc.commit()
  return promptFrontiers ?? doc.frontiers()
}

export const encodeUpdate = (bytes: Uint8Array) =>
  btoa(Array.from(bytes, (byte) => String.fromCharCode(byte)).join(''))
export const decodeUpdate = (value: string) =>
  Uint8Array.from(atob(value), (char) => char.charCodeAt(0))
