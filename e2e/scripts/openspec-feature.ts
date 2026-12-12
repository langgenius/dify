import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const fenceOpening = /^ {0,3}(`{3,}|~{3,})/

function closingFence(marker: string, length: number): RegExp {
  return new RegExp(`^ {0,3}${marker}{${length},}[ \\t]*$`)
}

export function extractGherkinFeatures(markdown: string, source: string): string[] {
  const lines = markdown.split(/\r?\n/)
  const features: string[] = []

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index] ?? ''
    const opening = fenceOpening.exec(line)
    if (!opening) continue

    const fence = opening[1] ?? ''
    const marker = fence.charAt(0)
    const length = fence.length
    const language = line.slice(opening[0].length).trim().split(/\s+/)[0] ?? ''
    const isClosing = closingFence(marker, length)
    const body: string[] = []
    let closed = false

    for (index += 1; index < lines.length; index += 1) {
      const current = lines[index] ?? ''
      if (isClosing.test(current)) {
        closed = true
        break
      }
      body.push(current)
    }

    if (language !== 'gherkin') continue
    if (!closed) throw new Error(`Unclosed Gherkin block in ${source}.`)
    const feature = body.join('\n')
    if (!feature.trim()) throw new Error(`Empty Gherkin block in ${source}.`)
    features.push(feature)
  }

  return features
}

export function generateOpenSpecFeatures(): string[] {
  const specsDir = fileURLToPath(new URL('../../openspec/specs/', import.meta.url))
  const outputDir = fileURLToPath(
    new URL('../cucumber-report/generated/openspec/', import.meta.url),
  )
  const capabilities = readdirSync(specsDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort()
  const features = capabilities.flatMap((capability) => {
    const source = join(specsDir, capability, 'spec.md')
    return extractGherkinFeatures(readFileSync(source, 'utf8'), source).map((gherkin, index) => ({
      path: join(outputDir, `${capability}-${index + 1}.feature`),
      gherkin,
    }))
  })
  if (!features.length) throw new Error('No executable OpenSpec features found.')

  mkdirSync(outputDir, { recursive: true })
  return features.map(({ path, gherkin }) => {
    writeFileSync(path, gherkin)
    return path
  })
}
