import type { SnippetDetail } from '@/models/snippet'
import { screen } from '@testing-library/react'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { SnippetCollapsedPreview } from '../snippet-collapsed-preview'
import { SnippetSidebarContent } from '../snippet-sidebar'

vi.mock('@/next/navigation', () => ({
  useRouter: () => ({ back: vi.fn() }),
  usePathname: () => '/snippets/snippet-1/orchestrate',
  useSelectedLayoutSegment: () => 'orchestrate',
  useSelectedLayoutSegments: () => ['orchestrate'],
}))

const unpublishedSnippet: SnippetDetail = {
  id: 'snippet-1',
  name: 'Snippet Title',
  description: 'Snippet description',
  updatedAt: '2026-04-15',
  usage: '42',
  tags: [],
  is_published: false,
}

describe('Snippet Evaluation navigation', () => {
  it('links to evaluation from the sidebar before the snippet is published', () => {
    render(
      <SnippetSidebarContent snippet={unpublishedSnippet} fields={[]} readonly evaluationEnabled />,
    )

    expect(screen.getByRole('link', { name: 'evaluation.title' })).toHaveAttribute(
      'href',
      '/snippets/snippet-1/evaluation',
    )
  })

  it('links to evaluation from the collapsed sidebar before the snippet is published', () => {
    render(
      <SnippetCollapsedPreview
        inputFieldCount={0}
        snippetId="snippet-1"
        section="orchestrate"
        evaluationEnabled
      />,
    )

    expect(screen.getByRole('link', { name: 'evaluation.title' })).toHaveAttribute(
      'href',
      '/snippets/snippet-1/evaluation',
    )
  })
})
