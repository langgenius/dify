import { describe, expect, it } from 'vite-plus/test'
import { extractGherkinFeatures } from '../scripts/openspec-feature.ts'

const feature = `@agent-v2 @authenticated
Feature: Agent v2 Access Point
  @core
  Scenario: Access Point keeps unpublished Agent v2 access unavailable
    Given I am signed in as the default E2E admin
    And an Agent v2 test agent has been created via API
    Then the unpublished Agent v2 access surfaces should be unavailable`

function fenced(marker: string, body = feature): string {
  return `${marker}gherkin\n${body}\n${marker}\n`
}

describe('OpenSpec Gherkin extraction', () => {
  it('extracts the same feature from three- and four-backtick fences', () => {
    expect(extractGherkinFeatures(fenced('```'), 'spec.md')).toEqual([feature])
    expect(extractGherkinFeatures(fenced('````'), 'spec.md')).toEqual([feature])
  })

  it('keeps a shorter fence inside a longer Gherkin fence', () => {
    const body = `${feature}\n"""\n${'```'}text\n${'```'}\n"""`

    expect(extractGherkinFeatures(fenced('````', body), 'spec.md')).toEqual([body])
  })

  it('ignores Gherkin-looking text inside another fenced block', () => {
    const markdown = `${'````'}markdown\n${'```'}gherkin\n${feature}\n${'```'}\n${'````'}\n`

    expect(extractGherkinFeatures(markdown, 'spec.md')).toEqual([])
  })

  it('rejects an unclosed Gherkin block', () => {
    expect(() => extractGherkinFeatures('````gherkin\nFeature: x\n', 'spec.md')).toThrow(
      'Unclosed Gherkin block in spec.md.',
    )
  })

  it('rejects an empty Gherkin block', () => {
    expect(() => extractGherkinFeatures('```gherkin\n\n```\n', 'spec.md')).toThrow(
      'Empty Gherkin block in spec.md.',
    )
  })
})
