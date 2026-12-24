import { render, screen } from '@testing-library/react'
import { TestRunGuidanceCard } from '../test-run-guidance-card'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

it('points to Evaluation without offering a way to dismiss the guidance', () => {
  render(<TestRunGuidanceCard href="/app/app-1/evaluation" />)

  expect(screen.getByText('evaluation.testRunGuidance.description')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'evaluation.testRunGuidance.action' })).toHaveAttribute(
    'href',
    '/app/app-1/evaluation',
  )
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})
