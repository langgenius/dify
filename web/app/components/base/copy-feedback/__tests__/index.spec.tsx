import { Button } from '@langgenius/dify-ui/button'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@langgenius/dify-ui/input-group'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef } from 'react'
import { CopyFeedback } from '..'

it('copies content and keeps the success feedback available after clicking', async () => {
  const user = userEvent.setup()
  render(<CopyFeedback content="test content" />)
  const button = screen.getByRole('button', { name: 'common.operation.copy' })
  expect(button).not.toHaveAttribute('data-copied')
  await user.hover(button)
  expect(await screen.findByText('common.operation.copy')).toBeInTheDocument()
  await user.click(button)

  expect(await navigator.clipboard.readText()).toBe('test content')
  expect(await screen.findByRole('button', { name: 'common.operation.copied' })).toHaveAttribute(
    'data-copied',
    '',
  )
  expect(await screen.findByText('common.operation.copied')).toBeInTheDocument()
})

it('composes with function render, forwards ref, shows tooltip, and merges caller onClick', async () => {
  const user = userEvent.setup()
  const buttonRef = createRef<HTMLButtonElement>()
  const handleClick = vi.fn()

  render(
    <InputGroup>
      <InputGroupInput aria-label="Webhook URL" readOnly value="https://example.com/hook" />
      <InputGroupAddon align="inline-end">
        <CopyFeedback
          ref={buttonRef}
          content="https://example.com/hook"
          onClick={handleClick}
          render={(props) => <InputGroupButton {...props} />}
        />
      </InputGroupAddon>
    </InputGroup>,
  )

  const button = screen.getByRole('button', { name: 'common.operation.copy' })
  expect(buttonRef.current).toBe(button)
  await user.hover(button)
  expect(await screen.findByText('common.operation.copy')).toBeInTheDocument()
  await user.click(button)

  expect(handleClick).toHaveBeenCalledTimes(1)
  expect(await navigator.clipboard.readText()).toBe('https://example.com/hook')
  expect(await screen.findByRole('button', { name: 'common.operation.copied' })).toHaveAttribute(
    'data-copied',
    '',
  )
  expect(await screen.findByText('common.operation.copied')).toBeInTheDocument()
})

it('composes with element render and merges props onto the rendered button', async () => {
  const user = userEvent.setup()
  const handleElementClick = vi.fn()
  const handleCopyClick = vi.fn()

  render(
    <CopyFeedback
      content="element-copy"
      onClick={handleCopyClick}
      render={<Button variant="tertiary" size="sm" onClick={handleElementClick} />}
    />,
  )

  const button = screen.getByRole('button', { name: 'common.operation.copy' })
  await user.click(button)

  expect(handleElementClick).toHaveBeenCalledTimes(1)
  expect(handleCopyClick).toHaveBeenCalledTimes(1)
  expect(await navigator.clipboard.readText()).toBe('element-copy')
  expect(await screen.findByRole('button', { name: 'common.operation.copied' })).toHaveAttribute(
    'data-copied',
    '',
  )
})
