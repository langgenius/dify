import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

export function extractAgentRestoreFeature(markdown: string): string {
  const blocks = [...markdown.matchAll(/^```gherkin\r?\n([\s\S]*?)^```[ \t]*\r?$/gm)]
  const feature = blocks[0]?.[1]
  if (blocks.length !== 1 || !feature?.trim())
    throw new Error('Expected exactly one non-empty Gherkin block in the Agent V2 lifecycle spec.')
  return feature
}

export function generateAgentRestoreFeature(): string {
  const spec = new URL('../../openspec/specs/agent-v2-lifecycle/spec.md', import.meta.url)
  const output = fileURLToPath(
    new URL('../cucumber-report/generated/agent-v2-restore.feature', import.meta.url),
  )
  const feature = extractAgentRestoreFeature(readFileSync(spec, 'utf8'))
  mkdirSync(dirname(output), { recursive: true })
  writeFileSync(output, feature)
  return output
}
