import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PromptMenuItem } from '../prompt-option'

it('ignores selection and hover while disabled, then enables both actions', async () => {
  const user = userEvent.setup()
  const onClick = vi.fn()
  const onMouseEnter = vi.fn()
  const props = {
    icon: <span />,
    title: 'Insert variable',
    isSelected: false,
    onClick,
    onMouseEnter,
  }
  const { rerender } = render(<PromptMenuItem {...props} disabled />)
  const option = screen.getByText('Insert variable')
  await user.hover(option)
  await user.click(option)
  expect(onClick).not.toHaveBeenCalled()
  expect(onMouseEnter).not.toHaveBeenCalled()
  await user.unhover(option)
  rerender(<PromptMenuItem {...props} />)
  await user.hover(option)
  await user.click(option)
  expect(onMouseEnter).toHaveBeenCalledOnce()
  expect(onClick).toHaveBeenCalledOnce()
})
