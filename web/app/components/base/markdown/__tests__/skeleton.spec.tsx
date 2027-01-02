import { act, render, screen } from '@testing-library/react'
import { Markdown, MarkdownSkeleton } from '../index'

it('shows the text at once after the skeleton has loaded the renderer', async () => {
  const { rerender } = render(<MarkdownSkeleton>Loading lines</MarkdownSkeleton>)
  await act(async () => {
    await import('../streamdown-wrapper')
  })

  rerender(<Markdown content="Loaded text" />)
  expect(screen.getByText('Loaded text')).toBeInTheDocument()
})
