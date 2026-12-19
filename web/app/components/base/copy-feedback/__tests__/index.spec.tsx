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

it('composes with render, forwards ref, and merges caller onClick', async () => {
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
  await user.click(button)

  expect(handleClick).toHaveBeenCalledTimes(1)
  expect(await navigator.clipboard.readText()).toBe('https://example.com/hook')
  expect(await screen.findByRole('button', { name: 'common.operation.copied' })).toHaveAttribute(
    'data-copied',
    '',
  )
})
