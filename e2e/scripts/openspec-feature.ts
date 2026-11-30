import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export function extractGherkinFeatures(markdown: string, source: string): string[] {
  const openings = [...markdown.matchAll(/^```gherkin[ \t]*\r?$/gm)]
  const blocks = [...markdown.matchAll(/^```gherkin[ \t]*\r?\n([\s\S]*?)^```[ \t]*\r?$/gm)]
  if (blocks.length !== openings.length) throw new Error(`Unclosed Gherkin block in ${source}.`)

  return blocks.map(([, feature]) => {
    if (!feature?.trim()) throw new Error(`Empty Gherkin block in ${source}.`)
    return feature
  })
}

export function generateAgentV2Features(): string[] {
  const specsDir = fileURLToPath(new URL('../../openspec/specs/', import.meta.url))
  const outputDir = fileURLToPath(
    new URL('../cucumber-report/generated/openspec/', import.meta.url),
  )
  const capabilities = readdirSync(specsDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name.startsWith('agent-v2-'))
    .map((entry) => entry.name)
    .sort()
  const features = capabilities.flatMap((capability) => {
    const source = join(specsDir, capability, 'spec.md')
    return extractGherkinFeatures(readFileSync(source, 'utf8'), source).map((gherkin, index) => ({
      path: join(outputDir, `${capability}-${index + 1}.feature`),
      gherkin,
    }))
  })
  if (!features.length) throw new Error('No executable Agent V2 OpenSpec features found.')

  mkdirSync(outputDir, { recursive: true })
  return features.map(({ path, gherkin }) => {
    writeFileSync(path, gherkin)
    return path
  })
}
