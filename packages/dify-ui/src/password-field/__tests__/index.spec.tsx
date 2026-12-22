import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Field, FieldError, FieldLabel } from '../../field'
import { Input } from '../../input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '../../input-group'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '../index'

describe('PasswordField', () => {
  it('should reveal and mask the value through a toggle with a constant name', async () => {
    const screen = await render(
      <Field name="password">
        <FieldLabel>Password</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput autoComplete="current-password" defaultValue="secret" />
            <PasswordFieldToggle aria-label="Show password" />
          </PasswordFieldGroup>
        </PasswordField>
      </Field>,
    )
    const input = screen.getByLabelText('Password')
    const toggle = screen.getByRole('button', { name: 'Show password' })

    await expect.element(input).toHaveAttribute('type', 'password')
    await expect.element(input).toHaveAttribute('autocomplete', 'current-password')
    await expect.element(toggle).toHaveAttribute('aria-pressed', 'false')

    await toggle.click()

    await expect.element(input).toHaveAttribute('type', 'text')
    await expect.element(toggle).toHaveAttribute('aria-pressed', 'true')

    await toggle.click()

    await expect.element(input).toHaveAttribute('type', 'password')
    await expect.element(toggle).toHaveAttribute('aria-pressed', 'false')
  })

  it('should span the input across the whole surface so autofill colors the field as one piece', async () => {
    const screen = await render(
      <PasswordField>
        <PasswordFieldGroup data-testid="group" className="w-80">
          <PasswordFieldInput aria-label="Password" autoComplete="current-password" />
          <PasswordFieldToggle aria-label="Show password" />
        </PasswordFieldGroup>
      </PasswordField>,
    )
    const group = screen.getByTestId('group').element() as HTMLElement
    const input = screen.getByLabelText('Password').element()
    const toggle = screen.getByRole('button', { name: 'Show password' }).element()
    const inputRect = input.getBoundingClientRect()
    const toggleRect = toggle.getBoundingClientRect()
    const textEnd = inputRect.right - Number.parseFloat(getComputedStyle(input).paddingInlineEnd)

    expect(inputRect.width).toBe(group.clientWidth)
    expect(inputRect.height).toBe(group.clientHeight)
    expect(toggleRect.right).toBeLessThanOrEqual(inputRect.right)
    expect(textEnd).toBeLessThanOrEqual(toggleRect.left)
  })

  it('should stack the outgoing and incoming eye icons while they swap', async () => {
    const animationSettings = globalThis as typeof globalThis & {
      BASE_UI_ANIMATIONS_DISABLED: boolean
    }
    const animationsDisabled = animationSettings.BASE_UI_ANIMATIONS_DISABLED
    animationSettings.BASE_UI_ANIMATIONS_DISABLED = false

    try {
      const screen = await render(
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput aria-label="Password" autoComplete="current-password" />
            <PasswordFieldToggle aria-label="Show password" />
          </PasswordFieldGroup>
        </PasswordField>,
      )
      const toggle = screen.getByRole('button', { name: 'Show password' }).element()

      const iconCenters = () =>
        [...toggle.querySelectorAll('[aria-hidden="true"]')].map((icon) => {
          const rect = icon.getBoundingClientRect()
          return rect.left + rect.width / 2
        })

      ;(toggle as HTMLButtonElement).click()

      await expect.poll(() => iconCenters().length, { interval: 5 }).toBe(2)
      const [outgoing, incoming] = iconCenters()
      expect(outgoing).toBe(incoming)
    } finally {
      animationSettings.BASE_UI_ANIMATIONS_DISABLED = animationsDisabled
    }
  })

  it.each([{ size: 'sm' as const }, { size: 'md' as const }, { size: 'lg' as const }])(
    'should line up with a standalone Input and an InputGroup end icon of size $size',
    async ({ size }) => {
      const screen = await render(
        <div className="grid w-80 gap-2">
          <Input size={size} aria-label="Standalone" />
          <InputGroup size={size}>
            <InputGroupInput aria-label="Grouped" />
            <InputGroupAddon align="inline-end">
              <span
                data-testid="end-icon"
                className="i-dify-ui-ri-eye-line size-4"
                aria-hidden="true"
              />
            </InputGroupAddon>
          </InputGroup>
          <PasswordField>
            <PasswordFieldGroup size={size} data-testid="group">
              <PasswordFieldInput aria-label="Password" autoComplete="current-password" />
              <PasswordFieldToggle aria-label="Show password" />
            </PasswordFieldGroup>
          </PasswordField>
        </div>,
      )
      const standalone = screen.getByRole('textbox', { name: 'Standalone' }).element()
      const group = screen.getByTestId('group').element()
      const password = screen.getByLabelText('Password').element()
      const toggleIcon = screen
        .getByRole('button', { name: 'Show password' })
        .element()
        .querySelector('[aria-hidden="true"]')!
      const endIcon = screen.getByTestId('end-icon').element()
      const textStart = (input: Element, surface: Element) =>
        input.getBoundingClientRect().left +
        Number.parseFloat(getComputedStyle(input).borderInlineStartWidth) +
        Number.parseFloat(getComputedStyle(input).paddingInlineStart) -
        surface.getBoundingClientRect().left
      const textEnd =
        password.getBoundingClientRect().right -
        Number.parseFloat(getComputedStyle(password).paddingInlineEnd)

      expect(group.getBoundingClientRect().height).toBe(standalone.getBoundingClientRect().height)
      expect(textStart(password, group)).toBe(textStart(standalone, standalone))
      expect(getComputedStyle(password).fontSize).toBe(getComputedStyle(standalone).fontSize)
      expect(toggleIcon.getBoundingClientRect().width).toBe(endIcon.getBoundingClientRect().width)
      expect(toggleIcon.getBoundingClientRect().right).toBe(endIcon.getBoundingClientRect().right)
      expect(textEnd).toBeLessThanOrEqual(toggleIcon.getBoundingClientRect().left)
    },
  )

  describe('accessibility', () => {
    it('has no axe violations across default, invalid, read-only, and disabled states in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="grid w-80 gap-3">
          <Field name="password">
            <FieldLabel>Password</FieldLabel>
            <PasswordField>
              <PasswordFieldGroup>
                <PasswordFieldInput autoComplete="current-password" defaultValue="correct-horse" />
                <PasswordFieldToggle aria-label="Show password" />
              </PasswordFieldGroup>
            </PasswordField>
          </Field>
          <Field name="invalidPassword" invalid>
            <FieldLabel>Invalid</FieldLabel>
            <PasswordField>
              <PasswordFieldGroup>
                <PasswordFieldInput autoComplete="new-password" defaultValue="short" />
                <PasswordFieldToggle aria-label="Show invalid password" />
              </PasswordFieldGroup>
            </PasswordField>
            <FieldError match>Use at least 8 characters with letters and numbers.</FieldError>
          </Field>
          <Field name="readonlyPassword">
            <FieldLabel>Read-only</FieldLabel>
            <PasswordField>
              <PasswordFieldGroup>
                <PasswordFieldInput
                  autoComplete="current-password"
                  readOnly
                  defaultValue="correct-horse"
                />
                <PasswordFieldToggle aria-label="Show read-only password" />
              </PasswordFieldGroup>
            </PasswordField>
          </Field>
          <Field name="disabledPassword">
            <FieldLabel>Disabled</FieldLabel>
            <PasswordField disabled>
              <PasswordFieldGroup>
                <PasswordFieldInput autoComplete="current-password" defaultValue="correct-horse" />
                <PasswordFieldToggle aria-label="Show disabled password" />
              </PasswordFieldGroup>
            </PasswordField>
          </Field>
        </div>
      ))
    })
  })
})
