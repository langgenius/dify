import { describe, expect, it } from 'vite-plus/test'
import { parseChangelog, readChangelog, releasesStructuredData } from '../releases'
import { releasesToMarkdown } from '../releases-markdown'

const sampleChangelog = `# @langgenius/dify-ui

## 0.2.0 — 2026-12-15

Highlights for the new release with \`SearchField\` and [Overlays](/guides/overlays).

### Added

- Added \`SearchField\` with **composition** support
  and escape handling.

### Fixed

- Fixed focus ring alignment on \`PageActions\`.

## 0.1.0

- Initial release.
`

describe('releases changelog pipeline', () => {
  it('parses versions, optional dates, subsections, paragraphs and wrapped bullets', () => {
    const releases = parseChangelog(sampleChangelog)
    expect(releases).toHaveLength(2)

    const [latest, initial] = releases
    expect(latest?.version).toBe('0.2.0')
    expect(latest?.date).toBe('2026-12-15')
    expect(latest?.sections).toHaveLength(3)
    expect(latest?.sections[0]?.heading).toBeNull()
    expect(latest?.sections[0]?.paragraphs).toHaveLength(1)
    expect(latest?.sections[1]?.heading).toBe('Added')
    expect(latest?.sections[1]?.items).toHaveLength(1)
    expect(latest?.sections[2]?.heading).toBe('Fixed')

    expect(initial?.version).toBe('0.1.0')
    expect(initial?.date).toBeNull()
    expect(initial?.sections).toHaveLength(1)
    expect(initial?.sections[0]?.items).toHaveLength(1)
  })

  it('renders releases back to clean Markdown and search structured data', () => {
    const releases = parseChangelog(sampleChangelog)
    const markdown = releasesToMarkdown(releases)
    expect(markdown).toContain('## 0.2.0 (2026-12-15)')
    expect(markdown).toContain('### Added')
    expect(markdown).toContain(
      '- Added `SearchField` with **composition** support and escape handling.',
    )
    expect(markdown).toContain('## 0.1.0\n\n- Initial release.')

    const structured = releasesStructuredData(releases)
    expect(structured).toHaveLength(2)
    expect(structured[0]?.heading).toBe('020')
    expect(structured[0]?.content).toContain('SearchField')
    expect(structured[1]).toEqual({
      heading: '010',
      content: 'Initial release.',
    })
  })

  it('reads the real @langgenius/dify-ui CHANGELOG.md', () => {
    const { file, releases } = readChangelog()
    expect(file.endsWith('CHANGELOG.md')).toBe(true)
    expect(releases.length).toBeGreaterThanOrEqual(2)
    expect(releases.at(-1)?.version).toBe('0.1.0')
  })
})
