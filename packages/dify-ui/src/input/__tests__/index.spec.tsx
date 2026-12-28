import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Field, FieldDescription, FieldError, FieldLabel } from '../../field'
import { Form } from '../../form'
import { Input } from '../index'

describe('Input', () => {
  it('should show keyboard focus when read-only', async () => {
    const screen = await render(<Input aria-label="API key" defaultValue="sk-test" readOnly />)
    const input = screen.getByRole('textbox', { name: 'API key' })
    const restingOutlineStyle = getComputedStyle(input.element()).outlineStyle

    await userEvent.keyboard('{Tab}')

    await expect.element(input).toHaveFocus()
    await expect
      .poll(() => getComputedStyle(input.element()).outlineStyle)
      .not.toBe(restingOutlineStyle)
  })

  it('should use Field invalid state', async () => {
    const screen = await render(
      <Field name="repositoryUrl" invalid>
        <FieldLabel>Repository URL</FieldLabel>
        <Input defaultValue="github.com/langgenius" />
      </Field>,
    )

    const input = screen.getByRole('textbox', { name: 'Repository URL' })

    await expect.element(input).toHaveAttribute('aria-invalid', 'true')
    await expect.element(input).toHaveAttribute('data-invalid')
  })

  it('should integrate with Field and Base UI Form validation', async () => {
    const onFormSubmit = vi.fn()
    const screen = await render(
      <Form aria-label="account form" onFormSubmit={onFormSubmit}>
        <Field name="email">
          <FieldLabel>Email</FieldLabel>
          <Input type="email" required />
          <FieldError match="valueMissing">Email is required.</FieldError>
        </Field>
        <button type="submit">Save</button>
      </Form>,
    )

    const input = screen.getByRole('textbox', { name: 'Email' })

    await screen.getByRole('button', { name: 'Save' }).click()

    await vi.waitFor(async () => {
      await expect.element(screen.getByText('Email is required.')).toBeInTheDocument()
      await expect.element(input).toHaveAttribute('aria-invalid', 'true')
      await expect.element(input).toHaveAttribute('data-invalid')
    })
    expect(onFormSubmit).not.toHaveBeenCalled()
  })

  it.each([
    { size: 'sm' as const, height: 24 },
    { size: 'md' as const, height: 32 },
    { size: 'lg' as const, height: 36 },
  ])('should be $height px tall at size $size', async ({ size, height }) => {
    const screen = await render(<Input size={size} aria-label="Name" />)

    expect(
      screen.getByRole('textbox', { name: 'Name' }).element().getBoundingClientRect().height,
    ).toBe(height)
  })

  describe('accessibility', () => {
    it('has no axe violations across filled, invalid, read-only, and disabled states in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="grid w-80 gap-3">
          <Field name="workspaceName">
            <FieldLabel>Workspace name</FieldLabel>
            <Input defaultValue="Customer knowledge base" />
            <FieldDescription>Visible to workspace members.</FieldDescription>
          </Field>
          <Field name="repositoryUrl" invalid>
            <FieldLabel>Invalid</FieldLabel>
            <Input defaultValue="github.com/langgenius" />
            <FieldError match>Enter a full URL including https://.</FieldError>
          </Field>
          <Field name="readonlyEndpoint">
            <FieldLabel>Read-only</FieldLabel>
            <Input readOnly defaultValue="https://api.example.com" />
          </Field>
          <Field name="disabledEmail">
            <FieldLabel>Disabled</FieldLabel>
            <Input disabled defaultValue="name@example.com" />
          </Field>
        </div>
      ))
    })
  })
})
