const MAX_NAME_LENGTH = 30
const clauseBoundary = /[—–;；\n\r。！？…]|[.!?]+(?=\s|$)/u
const leadIns = [
  /i\s+(?:want|need|would\s+like)\s+(?:to\s+)?/i,
  /(?:can|could|would)\s+you\s+(?:please\s+)?/i,
  /(?:please|help\s+me(?:\s+to)?|let'?s)\s+/i,
  /(?:set\s+up|build|create|make|design|generate|write|add|implement)\s+(?:me\s+)?/i,
  /(?:a|an|the)\s+/i,
  /(?:请|帮我|帮忙|我想要|我想|我需要|我要)\s*/u,
  /(?:创建|新建|搭建|生成|设计|编写|做)(?:一个|一份|一套|个)?\s*/u,
  /(?:一个|一份|一套)\s*/u,
]
const leadIn = new RegExp(`^(?:${leadIns.map((pattern) => pattern.source).join('|')})`, 'iu')
const hasLetter = /\p{L}/u

export function deriveAppName(prompt: string): string {
  const opening = (prompt.trim().split(clauseBoundary, 1)[0] ?? '').replace(/\s+/gu, ' ').trim()
  let title = opening
  for (let index = 0; index < 6; index += 1) {
    const next = title.replace(leadIn, '')
    if (next === title || !hasLetter.test(next)) break
    title = next
  }

  const characters = Array.from(title)
  let name = characters.slice(0, MAX_NAME_LENGTH).join('')
  const lastSpace = name.lastIndexOf(' ')
  if (characters.length > MAX_NAME_LENGTH && characters[MAX_NAME_LENGTH] !== ' ' && lastSpace > 0)
    name = name.slice(0, lastSpace)
  name = name.replace(/^[ ,.:;·\-—–、，。]+|[ ,.:;·\-—–、，。]+$/gu, '')
  if (title !== opening) name = name.charAt(0).toUpperCase() + name.slice(1)
  return hasLetter.test(name) ? name : ''
}
