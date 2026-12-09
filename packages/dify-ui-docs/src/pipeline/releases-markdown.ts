import type { ReleaseEntry } from '../data/releases'
import { inlineToMarkdown, richTextToMarkdown } from './rich-text'

function formatHeading(release: ReleaseEntry) {
  return release.date ? `## ${release.version} (${release.date})` : `## ${release.version}`
}

function releasesToMarkdown(releases: ReleaseEntry[]) {
  return releases
    .map((release) => {
      const blocks: string[] = [formatHeading(release)]
      for (const section of release.sections) {
        if (section.heading) blocks.push(`### ${section.heading}`)
        if (section.paragraphs.length > 0) blocks.push(richTextToMarkdown(section.paragraphs))
        if (section.items.length > 0) {
          blocks.push(section.items.map((item) => `- ${inlineToMarkdown(item)}`).join('\n'))
        }
      }
      return blocks.join('\n\n')
    })
    .join('\n\n')
}

export { releasesToMarkdown }
