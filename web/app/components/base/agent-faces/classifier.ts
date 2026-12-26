import type { FaceEyes, FaceTop } from './faces'
import type { FaceTemp } from './palette'
import { queryOptions } from '@tanstack/react-query'
import { isFaceEyes, isFaceTop } from './faces'
import { isFaceTemp } from './palette'

type AgentFaceWeight = 'heavy' | 'light'

function isAgentFaceWeight(value: string): value is AgentFaceWeight {
  return value === 'heavy' || value === 'light'
}

export type AgentFaceTextReadout = {
  eyes?: FaceEyes | 'unk'
  top?: FaceTop | 'unk'
  weight?: AgentFaceWeight | 'unk'
  temp?: FaceTemp | 'unk'
}

type AgentFaceClassifierHead = {
  readonly key: string
  readonly offset: number
  readonly classes: readonly string[]
}

type RawAgentFaceClassifier = {
  readonly buckets: number
  readonly bias: readonly number[]
  readonly margin: readonly number[]
  readonly heads: readonly AgentFaceClassifierHead[]
  readonly weights_int8_b64: string
}

export type AgentFaceClassifierModel = {
  readonly buckets: number
  readonly bias: readonly number[]
  readonly margin: readonly number[]
  readonly heads: readonly AgentFaceClassifierHead[]
  readonly weights: Int8Array
}

const TEXT_ENCODER = new TextEncoder()
const TEXT_PUNCT = new Set(' \t\n\r\f\v\u00A0\u3000，。、；：？！“”‘’（）《》【】—…·「」～')

export function fnv1a(str: string): number {
  let h = 0x811c9dc5
  for (const b of TEXT_ENCODER.encode(str)) {
    h ^= b
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return h >>> 0
}

function decodeAgentFaceClassifier(raw: RawAgentFaceClassifier): AgentFaceClassifierModel {
  const binary = atob(raw.weights_int8_b64)
  const weights = new Int8Array(binary.length)
  for (let i = 0; i < binary.length; i++) weights[i] = (binary.charCodeAt(i) << 24) >> 24
  return {
    buckets: raw.buckets,
    bias: raw.bias,
    margin: raw.margin,
    heads: raw.heads,
    weights,
  }
}

export async function loadAgentFaceClassifier(): Promise<AgentFaceClassifierModel> {
  const module = await import('./text-attrs.json')
  return decodeAgentFaceClassifier(module.default)
}

/**
 * Lazy-loaded TanStack Query resource for the ~101 KB gzip int8 text-attribute classifier.
 * Keeps `text-attrs.json` in an isolated async chunk that is prefetched on trigger intent
 * only for Dify native Agents and cached synchronously once loaded.
 */
export const agentFaceClassifierOptions = queryOptions({
  queryKey: ['agent-faces', 'text-classifier'] as const,
  staleTime: Infinity,
  gcTime: Infinity,
  networkMode: 'always',
  queryFn: loadAgentFaceClassifier,
})

function textRuns(text: string): Array<['a' | 'o', string]> {
  const out: Array<['a' | 'o', string]> = []
  let cur = ''
  let kind: 'a' | 'o' | 'p' | null = null
  for (let ch of text) {
    if (ch >= 'A' && ch <= 'Z') ch = String.fromCharCode(ch.charCodeAt(0) + 32)
    const code = ch.codePointAt(0) ?? 0
    const k: 'a' | 'o' | 'p' =
      (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')
        ? 'a'
        : code < 128 || TEXT_PUNCT.has(ch)
          ? 'p'
          : 'o'
    if (k !== kind && cur && (kind === 'a' || kind === 'o')) {
      out.push([kind, cur])
      cur = ''
    }
    kind = k
    if (k !== 'p') cur += ch
    else cur = ''
  }
  if (cur && (kind === 'a' || kind === 'o')) out.push([kind, cur])
  return out
}

/**
 * Pure-JS hashed n-gram int8 classifier from the Agent Faces v5.2 dev kit.
 * Predicts semantic traits (`eyes`, `top`, `weight`, `temp`) from agent name and description in <0.3ms.
 */
export function readAgentFaceText(
  model: AgentFaceClassifierModel,
  name: string,
  desc = '',
): AgentFaceTextReadout {
  const features: string[] = []
  for (const [prefix, text] of [
    ['n', name],
    ['d', desc],
  ] as const) {
    for (const [kind, run] of textRuns(text)) {
      if (kind === 'a') {
        features.push(`w:${run}`, `${prefix}w:${run}`)
        const padded = `<${run}>`
        for (let i = 0; i + 3 <= padded.length; i++) features.push(`g:${padded.slice(i, i + 3)}`)
      } else {
        const chars = Array.from(run)
        for (const c of chars) features.push(`u:${c}`, `${prefix}u:${c}`)
        for (let i = 0; i + 1 < chars.length; i++) features.push(`b:${chars[i]}${chars[i + 1]}`)
      }
    }
  }

  const mask = model.buckets - 1
  const buckets = [...new Set(features.map((feat) => fnv1a(feat) & mask))]
  const numClasses = model.bias.length
  const logits = model.bias.slice()

  for (const bucket of buckets) {
    const base = bucket * numClasses
    for (let j = 0; j < numClasses; j++) {
      logits[j] = (logits[j] ?? 0) + (model.weights[base + j] ?? 0)
    }
  }

  const readout: AgentFaceTextReadout = {}
  model.heads.forEach((head, headIndex) => {
    const segment = logits.slice(head.offset, head.offset + head.classes.length)
    let best = 0
    for (let j = 1; j < segment.length - 1; j++) {
      if ((segment[j] ?? -Infinity) > (segment[best] ?? -Infinity)) best = j
    }
    let runnerUp = -Infinity
    segment.forEach((score, j) => {
      if (j !== best && score > runnerUp) runnerUp = score
    })
    const predicted =
      (segment[best] ?? -Infinity) - runnerUp >= (model.margin[headIndex] ?? Infinity)
        ? (head.classes[best] ?? 'unk')
        : 'unk'
    if (head.key === 'eyes') {
      readout.eyes = predicted === 'unk' || isFaceEyes(predicted) ? predicted : 'unk'
    } else if (head.key === 'top') {
      readout.top = predicted === 'unk' || isFaceTop(predicted) ? predicted : 'unk'
    } else if (head.key === 'weight') {
      readout.weight = predicted === 'unk' || isAgentFaceWeight(predicted) ? predicted : 'unk'
    } else if (head.key === 'temp') {
      readout.temp = predicted === 'unk' || isFaceTemp(predicted) ? predicted : 'unk'
    }
  })
  return readout
}
