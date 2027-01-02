// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { formatPromptAgentReference, getPromptAgentReferenceIds } from '../agent-references'

const agentId = '01a259b9-d05e-72cc-a492-621367bf63cd'

describe('Prompt Agent references', () => {
  it('formats a canonical Agent ID and escapes token delimiters in the label', () => {
    expect(formatPromptAgentReference(agentId.toUpperCase(), 'Global [Review]§\n')).toBe(
      `[§agent:${agentId}:Global [Review]§]`,
    )
    expect(formatPromptAgentReference(agentId, '§\n')).toBe(`[§agent:${agentId}:${agentId}§]`)
  })

  it('bounds labels to the maximum supported number of characters', () => {
    const token = formatPromptAgentReference(agentId, '🦉'.repeat(256))
    expect(token).toBe(`[§agent:${agentId}:${'🦉'.repeat(255)}§]`)
    expect(getPromptAgentReferenceIds(token)).toEqual(new Set([agentId]))
  })

  it('deduplicates Agent identities in the Prompt and excludes legacy outputs and other types', () => {
    const secondId = '22222222-2222-4222-8222-222222222222'
    const prompt = [
      `[§agent:${agentId}:research§]`,
      `[§agent:{${agentId.replaceAll('-', '').toUpperCase()}}:same Agent§]`,
      `[§agent:${secondId}§]`,
      '[§agent:old title:output§]',
      '[§skill:reports:Reports§]',
      `@${agentId}`,
    ].join(' ')

    expect(getPromptAgentReferenceIds(prompt)).toEqual(new Set([agentId, secondId]))
  })
})
