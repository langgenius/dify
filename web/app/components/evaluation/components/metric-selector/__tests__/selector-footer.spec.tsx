import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import SelectorFooter from '../selector-footer'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path?: string) => `https://docs.example.com${path || ''}`,
}))

const props = {
  title: 'Custom Evaluator',
  addLabel: 'Add Custom Evaluator',
  description: 'Connect your published custom evaluators',
  infoLabel: 'Custom Evaluator',
  infoDescription: 'A custom evaluator is a workflow published as a custom evaluator.',
  createLabel: 'Create workflow',
  createHref: '/apps?create=blank&mode=workflow',
}

it('explains custom evaluators and opens workflow creation separately from adding one', async () => {
  const user = userEvent.setup()
  const onClick = vi.fn()
  render(<SelectorFooter {...props} onClick={onClick} />)

  await user.click(screen.getByRole('button', { name: 'Custom Evaluator' }))
  expect(await screen.findByText(props.infoDescription)).toBeInTheDocument()
  expect(onClick).not.toHaveBeenCalled()

  const createLink = screen.getByRole('link', { name: 'Create workflow' })
  expect(createLink).toHaveAttribute('href', props.createHref)
  expect(createLink).toHaveAttribute('target', '_blank')
  expect(createLink).toHaveAttribute('rel', 'noopener noreferrer')

  await user.click(screen.getByRole('button', { name: 'Add Custom Evaluator' }))
  expect(onClick).toHaveBeenCalledOnce()
})

it('keeps help and creation available when the custom evaluator limit disables adding', async () => {
  const user = userEvent.setup()
  const onClick = vi.fn()
  render(<SelectorFooter {...props} disabled onClick={onClick} />)

  expect(screen.getByRole('button', { name: 'Add Custom Evaluator' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: 'Custom Evaluator' }))
  expect(await screen.findByText(props.infoDescription)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Create workflow' })).toBeInTheDocument()
  expect(onClick).not.toHaveBeenCalled()
})

it('links the doc page from its explanation', async () => {
  const user = userEvent.setup()
  render(
    <SelectorFooter {...props} infoDocPath="/use-dify/build/workflow-chatflow" onClick={vi.fn()} />,
  )

  await user.click(screen.getByRole('button', { name: 'Custom Evaluator' }))
  const docLink = await screen.findByRole('link', { name: /operation\.learnMore/ })
  expect(docLink).toHaveAttribute(
    'href',
    'https://docs.example.com/use-dify/build/workflow-chatflow',
  )
  expect(docLink).toHaveAttribute('target', '_blank')
})
