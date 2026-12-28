import type {
  NumberFieldControlsProps,
  NumberFieldDecrementProps,
  NumberFieldIncrementProps,
  NumberFieldInputProps,
} from '../index'
import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Field, FieldError, FieldLabel } from '../../field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
} from '../index'

type RenderNumberFieldOptions = {
  defaultValue?: number
  inputProps?: Partial<NumberFieldInputProps>
  controlsProps?: Partial<NumberFieldControlsProps>
  incrementProps?: Partial<NumberFieldIncrementProps>
  decrementProps?: Partial<NumberFieldDecrementProps>
}

const renderNumberField = ({
  defaultValue = 8,
  inputProps,
  controlsProps,
  incrementProps,
  decrementProps,
}: RenderNumberFieldOptions = {}) => {
  return render(
    <NumberField defaultValue={defaultValue}>
      <NumberFieldGroup data-testid="group">
        <NumberFieldInput aria-label="Amount" {...inputProps} />
        {(controlsProps || incrementProps || decrementProps) && (
          <NumberFieldControls data-testid="controls" {...controlsProps}>
            <NumberFieldIncrement data-testid="increment" {...incrementProps} />
            <NumberFieldDecrement data-testid="decrement" {...decrementProps} />
          </NumberFieldControls>
        )}
      </NumberFieldGroup>
    </NumberField>,
  )
}

describe('NumberField wrapper', () => {
  describe('Group and input', () => {
    it('should show the compound focus surface when keyboard users enter without Field', async () => {
      const screen = await renderNumberField()
      const group = screen.getByTestId('group')
      const input = screen.getByRole('textbox', { name: 'Amount' })
      const restingOutlineStyle = getComputedStyle(group.element()).outlineStyle

      await userEvent.keyboard('{Tab}')

      await expect.element(input).toHaveFocus()
      await expect
        .poll(() => getComputedStyle(group.element()).outlineStyle)
        .not.toBe(restingOutlineStyle)
    })

    it('should surface field invalid state on the visual group', async () => {
      const screen = await render(
        <Field name="amount" invalid>
          <FieldLabel>Amount</FieldLabel>
          <NumberField defaultValue={8}>
            <NumberFieldGroup data-testid="group">
              <NumberFieldInput />
            </NumberFieldGroup>
          </NumberField>
        </Field>,
      )

      await expect.element(screen.getByTestId('group')).toHaveAttribute('data-invalid')
      await expect
        .element(screen.getByRole('textbox', { name: 'Amount' }))
        .toHaveAttribute('aria-invalid', 'true')
    })

    it('should disable autocomplete and expose placeholder and required state', async () => {
      const screen = await renderNumberField({
        inputProps: {
          placeholder: 'Regular placeholder',
          required: true,
        },
      })

      await expect
        .element(screen.getByRole('textbox', { name: 'Amount' }))
        .toHaveAttribute('autocomplete', 'off')
      await expect
        .element(screen.getByRole('textbox', { name: 'Amount' }))
        .toHaveAttribute('autocorrect', 'off')
      await expect
        .element(screen.getByRole('textbox', { name: 'Amount' }))
        .toHaveAttribute('placeholder', 'Regular placeholder')
      await expect.element(screen.getByRole('textbox', { name: 'Amount' })).toBeRequired()
    })
  })

  describe('Control buttons', () => {
    it('should provide english fallback aria labels and default icons when labels are not provided', async () => {
      const screen = await renderNumberField({
        controlsProps: {},
      })

      await expect
        .element(screen.getByRole('button', { name: 'Increment value' }))
        .toBeInTheDocument()
      await expect
        .element(screen.getByRole('button', { name: 'Decrement value' }))
        .toBeInTheDocument()
    })

    it('should preserve explicit aria labels and custom children', async () => {
      const screen = await renderNumberField({
        controlsProps: {},
        incrementProps: {
          'aria-label': 'Increase amount',
          children: <span data-testid="custom-increment-icon">+</span>,
        },
        decrementProps: {
          'aria-label': 'Decrease amount',
          children: <span data-testid="custom-decrement-icon">-</span>,
        },
      })

      expect(screen.getByRole('button', { name: 'Increase amount' }).element()).toContainElement(
        screen.getByTestId('custom-increment-icon').element(),
      )
      expect(screen.getByRole('button', { name: 'Decrease amount' }).element()).toContainElement(
        screen.getByTestId('custom-decrement-icon').element(),
      )
    })

    it('should keep the fallback aria labels when aria-label is omitted in props', async () => {
      const screen = await renderNumberField({
        controlsProps: {},
        incrementProps: {
          'aria-label': undefined,
        },
        decrementProps: {
          'aria-label': undefined,
        },
      })

      await expect
        .element(screen.getByRole('button', { name: 'Increment value' }))
        .toBeInTheDocument()
      await expect
        .element(screen.getByRole('button', { name: 'Decrement value' }))
        .toBeInTheDocument()
    })

    it('should rely on aria-labelledby when provided instead of injecting a fallback aria-label', async () => {
      const screen = await render(
        <React.Fragment>
          <span id="increment-label">Increment from label</span>
          <span id="decrement-label">Decrement from label</span>
          <NumberField defaultValue={8}>
            <NumberFieldGroup size="md">
              <NumberFieldInput aria-label="Amount" />
              <NumberFieldControls>
                <NumberFieldIncrement aria-labelledby="increment-label" />
                <NumberFieldDecrement aria-labelledby="decrement-label" />
              </NumberFieldControls>
            </NumberFieldGroup>
          </NumberField>
        </React.Fragment>,
      )

      await expect
        .element(screen.getByRole('button', { name: 'Increment from label' }))
        .not.toHaveAttribute('aria-label')
      await expect
        .element(screen.getByRole('button', { name: 'Decrement from label' }))
        .not.toHaveAttribute('aria-label')
    })
  })

  describe('Group size propagation', () => {
    it.each([
      {
        size: 'sm' as const,
        height: 24,
        controlsWidth: 20,
        unitGap: 5,
        unitEnd: 7,
        inputFont: '12px',
      },
      {
        size: 'md' as const,
        height: 32,
        controlsWidth: 24,
        unitGap: 6,
        unitEnd: 10,
        inputFont: '13px',
      },
      {
        size: 'lg' as const,
        height: 36,
        controlsWidth: 24,
        unitGap: 8,
        unitEnd: 14,
        inputFont: '14px',
      },
    ])(
      'should be $height px tall with $controlsWidth px steppers and a $unitGap px unit gap at size $size',
      async ({ size, height, controlsWidth, unitGap, unitEnd, inputFont }) => {
        const screen = await render(
          <NumberField defaultValue={8}>
            <NumberFieldGroup size={size} data-testid="group">
              <NumberFieldInput aria-label="Amount" />
              <NumberFieldUnit data-testid="unit">ms</NumberFieldUnit>
              <NumberFieldControls data-testid="controls">
                <NumberFieldIncrement />
                <NumberFieldDecrement />
              </NumberFieldControls>
            </NumberFieldGroup>
          </NumberField>,
        )

        expect(screen.getByTestId('group').element().getBoundingClientRect().height).toBe(height)
        expect(screen.getByTestId('controls').element().getBoundingClientRect().width).toBe(
          controlsWidth,
        )
        const input = screen.getByRole('textbox', { name: 'Amount' }).element()
        const unit = screen.getByTestId('unit').element()
        const inputTextEnd =
          input.getBoundingClientRect().right -
          Number.parseFloat(getComputedStyle(input).paddingRight)
        expect(unit.getBoundingClientRect().left - inputTextEnd).toBe(unitGap)
        expect(Number.parseFloat(getComputedStyle(unit).paddingRight)).toBe(unitEnd)
        expect(getComputedStyle(input).fontSize).toBe(inputFont)
        expect(getComputedStyle(unit).fontSize).toBe('13px')
      },
    )
  })
})

describe('NumberField invalid focus colors', () => {
  it.each(['light', 'dark'])(
    'preserves error colors through keyboard and pointer focus in %s',
    async (theme) => {
      const previousTheme = document.documentElement.dataset.theme
      document.documentElement.dataset.theme = theme
      try {
        const screen = await render(
          <React.Fragment>
            <Button>Before</Button>
            <Field invalid>
              <FieldLabel>Invalid value</FieldLabel>
              <NumberField defaultValue={120}>
                <NumberFieldGroup data-testid="invalid-surface">
                  <NumberFieldInput />
                </NumberFieldGroup>
              </NumberField>
            </Field>
          </React.Fragment>,
        )
        const input = screen.getByRole('textbox', { name: 'Invalid value' })
        const surface = screen.getByTestId('invalid-surface').element()
        const colors = () => {
          const style = getComputedStyle(surface)
          return [style.borderTopColor, style.backgroundColor]
        }
        const restingColors = colors()
        const restingOutlineStyle = getComputedStyle(surface).outlineStyle
        await screen.getByRole('button', { name: 'Before' }).click()
        await userEvent.keyboard('{Tab}')
        await expect.element(input).toHaveFocus()
        await expect.element(input).toHaveAttribute('aria-invalid', 'true')
        await expect.poll(colors).toEqual(restingColors)
        await expect
          .poll(() => getComputedStyle(surface).outlineStyle)
          .not.toBe(restingOutlineStyle)
        await input.click()
        await expect.poll(colors).toEqual(restingColors)
      } finally {
        document.documentElement.dataset.theme = previousTheme
      }
    },
  )
})

describe('accessibility', () => {
  it('has no axe violations across sizes, units, invalid, read-only, and disabled states in light and dark themes', async () => {
    await expectA11yThemes({
      rules: [
        {
          // `NumberFieldUnit` pairs `text-text-tertiary` with `NumberFieldGroup` `bg-components-input-bg-normal` (3.88:1 dark).
          id: 'color-contrast',
          selector: '*:not(html[data-theme="dark"] [role="group"] span.text-text-tertiary)',
        },
      ],
      render: () => (
        <div className="grid w-80 gap-3">
          <Field name="topK">
            <FieldLabel>Top K</FieldLabel>
            <NumberField defaultValue={3} min={1} max={10} step={1}>
              <NumberFieldGroup>
                <NumberFieldInput />
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
          </Field>
          <Field name="maxTokens">
            <FieldLabel>Max tokens</FieldLabel>
            <NumberField defaultValue={512} min={1} max={4000} step={32}>
              <NumberFieldGroup size="lg">
                <NumberFieldInput />
                <NumberFieldUnit>tokens</NumberFieldUnit>
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
          </Field>
          <Field name="invalidThreshold" invalid>
            <FieldLabel>Invalid threshold</FieldLabel>
            <NumberField defaultValue={120} min={0} max={100}>
              <NumberFieldGroup>
                <NumberFieldInput />
                <NumberFieldUnit>%</NumberFieldUnit>
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
            <FieldError match>Use a value from 0 to 100.</FieldError>
          </Field>
          <Field name="readonlyThreshold">
            <FieldLabel>Read-only threshold</FieldLabel>
            <NumberField defaultValue={92} min={0} max={100} readOnly>
              <NumberFieldGroup>
                <NumberFieldInput />
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
          </Field>
          <Field name="disabledThreshold">
            <FieldLabel>Disabled threshold</FieldLabel>
            <NumberField defaultValue={5} min={0} max={10} disabled>
              <NumberFieldGroup>
                <NumberFieldInput />
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
          </Field>
        </div>
      ),
    })
  })
})
