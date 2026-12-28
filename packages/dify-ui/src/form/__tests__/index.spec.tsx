import { describe, expect, it, vi } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Checkbox } from '../../checkbox'
import { CheckboxGroup } from '../../checkbox-group'
import { Field, FieldDescription, FieldItem, FieldLabel } from '../../field'
import { Fieldset, FieldsetLegend } from '../../fieldset'
import { Input } from '../../input'
import { Form } from '../index'

describe('Form primitive', () => {
  it('should call onFormSubmit with submitted values', async () => {
    const onFormSubmit = vi.fn()
    const screen = await render(
      <Form aria-label="api form" onFormSubmit={onFormSubmit}>
        <Field name="endpoint">
          <FieldLabel>Endpoint</FieldLabel>
          <Input defaultValue="https://api.example.com" />
        </Field>
        <button type="submit">Save</button>
      </Form>,
    )

    await screen.getByRole('button', { name: 'Save' }).click()

    expect(onFormSubmit).toHaveBeenCalledTimes(1)
    expect(onFormSubmit.mock.calls[0]?.[0]).toMatchObject({
      endpoint: 'https://api.example.com',
    })
  })

  it('should expose externally supplied errors through FieldError consumers', async () => {
    const screen = await render(
      <Form aria-label="server form" errors={{ token: 'Token has expired.' }}>
        <Field name="token">
          <FieldLabel>Token</FieldLabel>
          <Input defaultValue="expired" />
        </Field>
      </Form>,
    )

    await expect
      .element(screen.getByRole('textbox', { name: 'Token' }))
      .toHaveAttribute('aria-invalid', 'true')
  })

  describe('accessibility', () => {
    it('has no axe violations across form fields, fieldset, and submit action in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <Form
          aria-label="Workspace form"
          className="grid w-96 gap-4"
          onFormSubmit={() => undefined}
        >
          <Field name="name">
            <FieldLabel>Name</FieldLabel>
            <Input required defaultValue="Acme workspace" />
          </Field>
          <Field name="email">
            <FieldLabel>Email</FieldLabel>
            <Input type="email" required defaultValue="name@example.com" />
            <FieldDescription>Used for account notifications.</FieldDescription>
          </Field>
          <Field name="features">
            <Fieldset render={<CheckboxGroup defaultValue={['search']} />}>
              <FieldsetLegend>Features</FieldsetLegend>
              <div className="grid gap-2">
                <FieldItem>
                  <FieldLabel className="flex items-center gap-2">
                    <Checkbox value="search" />
                    Search
                  </FieldLabel>
                </FieldItem>
                <FieldItem>
                  <FieldLabel className="flex items-center gap-2">
                    <Checkbox value="analytics" />
                    Analytics
                  </FieldLabel>
                </FieldItem>
              </div>
            </Fieldset>
          </Field>
          <div className="flex justify-end">
            <Button type="submit" variant="primary">
              Save
            </Button>
          </div>
        </Form>
      ))
    })
  })
})
