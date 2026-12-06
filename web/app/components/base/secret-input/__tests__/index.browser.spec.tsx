import type { ReactNode } from 'react'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { SecretInput } from '..'

function ControlledSecret({
  endAddon,
  onSubmit,
}: {
  endAddon?: ReactNode
  onSubmit: (values: Record<string, unknown>) => void
}) {
  const [value, setValue] = useState('')
  return (
    <Form onFormSubmit={onSubmit}>
      <Field name="api_key">
        <FieldLabel>API key</FieldLabel>
        <SecretInput value={value} onValueChange={setValue} endAddon={endAddon} />
      </Field>
      <button type="submit">Save</button>
    </Form>
  )
}

it.each([
  { name: 'without end content', endAddon: undefined },
  { name: 'with end content', endAddon: <button type="button">Copy</button> },
])('keeps a labeled secret masked and out of password managers $name', async ({ endAddon }) => {
  const onSubmit = vi.fn()
  const screen = await render(<ControlledSecret endAddon={endAddon} onSubmit={onSubmit} />)
  const input = screen.getByLabelText('API key')

  await expect.element(input).toHaveAttribute('type', 'password')
  await expect.element(input).toHaveAttribute('autocomplete', 'new-password')
  await expect.element(input).toHaveAttribute('data-1p-ignore', 'true')
  await expect.element(input).toHaveAttribute('data-lpignore', 'true')
  await expect.element(input).toHaveAttribute('data-bwignore', 'true')
  await expect.element(input).toHaveAttribute('data-form-type', 'other')

  await userEvent.type(input, 'sk-test')
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))
  await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
  expect(onSubmit.mock.calls[0]![0]).toEqual({ api_key: 'sk-test' })
})

it('places end content inside the field surface after the input', async () => {
  const screen = await render(
    <SecretInput
      aria-label="Token"
      defaultValue="secret"
      endAddon={<button type="button">Copy</button>}
    />,
  )
  const input = screen.getByLabelText('Token')
  const copy = screen.getByRole('button', { name: 'Copy' })

  await expect.element(copy).toBeVisible()
  expect(input.element().parentElement!.contains(copy.element())).toBe(true)
  expect(copy.element().getBoundingClientRect().left).toBeGreaterThanOrEqual(
    input.element().getBoundingClientRect().right,
  )
})

it('keeps the typed value and focus when end content appears', async () => {
  function Validated() {
    const [value, setValue] = useState('')
    return (
      <SecretInput
        aria-label="Token"
        value={value}
        onValueChange={setValue}
        endAddon={value.length > 2 ? <span>Valid</span> : null}
      />
    )
  }
  const screen = await render(<Validated />)
  const input = screen.getByLabelText('Token')

  await userEvent.type(input, 'abcd')
  await expect.element(screen.getByText('Valid')).toBeVisible()
  await expect.element(input).toHaveFocus()
  await expect.element(input).toHaveValue('abcd')
})
