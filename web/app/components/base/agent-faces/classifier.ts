import type { FaceEyes, FaceTop } from './faces'
import type { FaceTemp } from './palette'
import { isFaceEyes, isFaceTop } from './faces'
import { isFaceTemp } from './palette'
import textAttrsRaw from './text-attrs.json'

export const AGENT_FACE_WEIGHT_VALUES = ['heavy', 'light'] as const
export type AgentFaceWeight = (typeof AGENT_FACE_WEIGHT_VALUES)[number]

function isAgentFaceWeight(value: string): value is AgentFaceWeight {
  return value === 'heavy' || value === 'light'
}

export type AgentFaceTextReadout = {
  eyes?: FaceEyes | 'unk'
  top?: FaceTop | 'unk'
  weight?: AgentFaceWeight | 'unk'
  temp?: FaceTemp | 'unk'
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

let cachedWeights: Int8Array | null = null

function getDecodedWeights(): Int8Array {
  if (cachedWeights) return cachedWeights
  const binary = atob(textAttrsRaw.weights_int8_b64)
  const weights = new Int8Array(binary.length)
  for (let i = 0; i < binary.length; i++) weights[i] = (binary.charCodeAt(i) << 24) >> 24
  cachedWeights = weights
  return weights
}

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
export function readAgentFaceText(name: string, desc = ''): AgentFaceTextReadout {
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

  const decodedWeights = getDecodedWeights()
  const mask = textAttrsRaw.buckets - 1
  const buckets = [...new Set(features.map((feat) => fnv1a(feat) & mask))]
  const numClasses = textAttrsRaw.bias.length
  const logits = textAttrsRaw.bias.slice()

  for (const bucket of buckets) {
    const base = bucket * numClasses
    for (let j = 0; j < numClasses; j++) {
      logits[j] = (logits[j] ?? 0) + (decodedWeights[base + j] ?? 0)
    }
  }

  const readout: AgentFaceTextReadout = {}
  textAttrsRaw.heads.forEach((head, headIndex) => {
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
      (segment[best] ?? -Infinity) - runnerUp >= (textAttrsRaw.margin[headIndex] ?? Infinity)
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
