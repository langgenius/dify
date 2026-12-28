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

it('keeps a labeled secret masked and out of password managers', async () => {
  const onSubmit = vi.fn()
  const screen = await render(<ControlledSecret onSubmit={onSubmit} />)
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
