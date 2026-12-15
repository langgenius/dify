import type { StructuredDataContent } from 'fumadocs-core/mdx-plugins/remark-structure'
import type { ReleaseEntry, ReleaseSection } from '../data/releases'
import fs from 'node:fs'
import path from 'node:path'
import { difyUiPaths } from './api/dify-ui'
import { inlineToMarkdown, parseInline, richTextToMarkdown } from './rich-text'

const versionHeadingPattern = /^##\s+\[?([^\]\s]+)\]?(?:\s*(?:[-–—]\s*|\()(\d{4}-\d{2}-\d{2})\)?)?$/
const subsectionHeadingPattern = /^###[ \t]+(\S.*)$/
const bulletPattern = /^[-*][ \t]+(\S.*)$/

function createSection(heading: string | null): ReleaseSection {
  return { heading, paragraphs: [], items: [] }
}

function parseChangelog(markdown: string): ReleaseEntry[] {
  const releases: ReleaseEntry[] = []
  let currentRelease: ReleaseEntry | null = null
  let currentSection: ReleaseSection | null = null
  let paragraphLines: string[] = []
  let itemLines: string[] = []

  const ensureSection = () => {
    if (!currentRelease) return null
    if (!currentSection) {
      currentSection = createSection(null)
      currentRelease.sections.push(currentSection)
    }
    return currentSection
  }

  const flushParagraph = () => {
    if (paragraphLines.length === 0) return
    const section = ensureSection()
    if (section) section.paragraphs.push(parseInline(paragraphLines.join(' ')))
    paragraphLines = []
  }

  const flushItem = () => {
    if (itemLines.length === 0) return
    const section = ensureSection()
    if (section) section.items.push(parseInline(itemLines.join(' ')))
    itemLines = []
  }

  for (const rawLine of markdown.replace(/\r\n?/g, '\n').split('\n')) {
    const trimmed = rawLine.trim()

    if (!trimmed) {
      flushParagraph()
      flushItem()
      continue
    }

    const versionMatch = versionHeadingPattern.exec(trimmed)
    if (versionMatch?.[1]) {
      flushParagraph()
      flushItem()
      currentRelease = {
        version: versionMatch[1],
        date: versionMatch[2] ?? null,
        sections: [],
      }
      currentSection = null
      releases.push(currentRelease)
      continue
    }

    if (!currentRelease) continue

    const subsectionMatch = subsectionHeadingPattern.exec(trimmed)
    if (subsectionMatch?.[1]) {
      flushParagraph()
      flushItem()
      currentSection = createSection(subsectionMatch[1])
      currentRelease.sections.push(currentSection)
      continue
    }

    const bulletMatch = bulletPattern.exec(trimmed)
    if (bulletMatch?.[1] !== undefined) {
      flushParagraph()
      flushItem()
      itemLines = [bulletMatch[1].trim()]
      continue
    }

    if (itemLines.length > 0 && /^\s+/.test(rawLine)) {
      itemLines.push(trimmed)
      continue
    }

    flushItem()
    paragraphLines.push(trimmed)
  }

  flushParagraph()
  flushItem()

  return releases
}

function readChangelog(): { file: string; releases: ReleaseEntry[] } {
  const file = path.join(difyUiPaths().root, 'CHANGELOG.md')
  const markdown = fs.readFileSync(file, 'utf8')
  const releases = parseChangelog(markdown)
  if (releases.length === 0) {
    throw new Error(`No releases found in ${file}`)
  }
  return { file, releases }
}

function releaseHeadingSlug(version: string) {
  return version
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, '')
    .trim()
    .replace(/\s+/g, '-')
}

function releasesStructuredData(releases: ReleaseEntry[]): StructuredDataContent[] {
  return releases.flatMap((release) => {
    const parts: string[] = []
    for (const section of release.sections) {
      if (section.heading) parts.push(section.heading)
      if (section.paragraphs.length > 0) parts.push(richTextToMarkdown(section.paragraphs, ' '))
      for (const item of section.items) parts.push(inlineToMarkdown(item))
    }
    if (parts.length === 0) return []
    return [{ heading: releaseHeadingSlug(release.version), content: parts.join(' ') }]
  })
}

export { parseChangelog, readChangelog, releasesStructuredData }
