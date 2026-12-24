import type { SnippetDetail } from '@/models/snippet'
import { screen } from '@testing-library/react'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createTestNavigation } from '@/test/navigation'
import { SnippetCollapsedPreview } from '../snippet-collapsed-preview'
import { SnippetSidebarContent } from '../snippet-sidebar'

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
    const { NavigationProvider } = createTestNavigation({ url: '/snippets/snippet-1/orchestrate' })
    render(
      <NavigationProvider>
        <SnippetSidebarContent
          snippet={unpublishedSnippet}
          fields={[]}
          readonly
          evaluationEnabled
        />
      </NavigationProvider>,
    )

    expect(screen.getByRole('link', { name: 'evaluation.title' })).toHaveAttribute(
      'href',
      '/snippets/snippet-1/evaluation',
    )
  })

  it('links to evaluation from the collapsed sidebar before the snippet is published', () => {
    const { NavigationProvider } = createTestNavigation({ url: '/snippets/snippet-1/orchestrate' })
    render(
      <NavigationProvider>
        <SnippetCollapsedPreview
          inputFieldCount={0}
          snippetId="snippet-1"
          section="orchestrate"
          evaluationEnabled
        />
      </NavigationProvider>,
    )

    expect(screen.getByRole('link', { name: 'evaluation.title' })).toHaveAttribute(
      'href',
      '/snippets/snippet-1/evaluation',
    )
  })
})
