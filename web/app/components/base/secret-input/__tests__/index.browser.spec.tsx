import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { SecretInput } from '..'

function ControlledSecret({ onSubmit }: { onSubmit: (values: Record<string, unknown>) => void }) {
  const [value, setValue] = useState('')
  return (
    <Form onFormSubmit={onSubmit}>
      <Field name="api_key">
        <FieldLabel>API key</FieldLabel>
        <SecretInput value={value} onValueChange={setValue} />
      </Field>
      <button type="submit">Save</button>
    </Form>
  )
}

it('keeps a labeled secret masked and out of password managers until the user reveals it', async () => {
  const onSubmit = vi.fn()
  const screen = await render(<ControlledSecret onSubmit={onSubmit} />)
  const input = screen.getByLabelText('API key')
  const toggle = screen.getByRole('button', { name: 'common.operation.showSecret' })

  await expect.element(input).toHaveAttribute('type', 'password')
  await expect.element(input).toHaveAttribute('autocomplete', 'new-password')
  await expect.element(input).toHaveAttribute('data-1p-ignore', 'true')
  await expect.element(input).toHaveAttribute('data-lpignore', 'true')
  await expect.element(input).toHaveAttribute('data-bwignore', 'true')
  await expect.element(input).toHaveAttribute('data-form-type', 'other')

  await userEvent.type(input, 'sk-test')
  await userEvent.click(toggle)
  await expect.element(toggle).toHaveAttribute('aria-pressed', 'true')
  await expect.element(input).toHaveAttribute('type', 'text')
  await expect.element(input).toHaveValue('sk-test')

  await userEvent.click(toggle)
  await expect.element(input).toHaveAttribute('type', 'password')

  await userEvent.click(screen.getByRole('button', { name: 'Save' }))
  await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
  expect(onSubmit.mock.calls[0]![0]).toEqual({ api_key: 'sk-test' })
})

it('disables the input and the visibility toggle together', async () => {
  const screen = await render(<SecretInput aria-label="Token" disabled defaultValue="secret" />)

  await expect.element(screen.getByLabelText('Token')).toBeDisabled()
  await expect
    .element(screen.getByRole('button', { name: 'common.operation.showSecret' }))
    .toBeDisabled()
})

it('lets a read-only secret be revealed without becoming editable', async () => {
  const screen = await render(<SecretInput aria-label="Token" readOnly defaultValue="secret" />)
  const input = screen.getByLabelText('Token')

  await userEvent.click(screen.getByRole('button', { name: 'common.operation.showSecret' }))
  await expect.element(input).toHaveAttribute('type', 'text')
  await userEvent.type(input, 'x')
  await expect.element(input).toHaveValue('secret')
})

it('places end content after the visibility toggle inside the field surface', async () => {
  const screen = await render(
    <SecretInput
      aria-label="Token"
      defaultValue="secret"
      endAddon={<button type="button">Copy</button>}
    />,
  )
  const toggle = screen.getByRole('button', { name: 'common.operation.showSecret' })
  const copy = screen.getByRole('button', { name: 'Copy' })
  const surface = screen.getByLabelText('Token').element().parentElement!

  await expect.element(copy).toBeVisible()
  expect(surface.contains(copy.element())).toBe(true)
  expect(
    toggle.element().compareDocumentPosition(copy.element()) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(copy.element().getBoundingClientRect().left).toBeGreaterThanOrEqual(
    toggle.element().getBoundingClientRect().right,
  )
})
