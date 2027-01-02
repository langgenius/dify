import { render as renderWithoutRouter, screen } from '@testing-library/react'
import { createRouterTestRenderer } from '@/test/navigation'
import { TestRunGuidanceCard } from '../test-run-guidance-card'

const render = createRouterTestRenderer(renderWithoutRouter)

it('points to Evaluation without offering a way to dismiss the guidance', () => {
  render(<TestRunGuidanceCard href="/app/app-1/evaluation" />)

  expect(screen.getByText('evaluation.testRunGuidance.description')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'evaluation.testRunGuidance.action' })).toHaveAttribute(
    'href',
    '/app/app-1/evaluation',
  )
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})
