import type { RadioGroupProps, RadioProps } from '../index'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Field, FieldItem, FieldLabel } from '../../field'
import { Fieldset, FieldsetLegend } from '../../fieldset'
import { Radio, RadioControl, RadioGroup, RadioItem, RadioSkeleton } from '../index'

type TestRadioGroupProps<Value = string> = RadioGroupProps<Value> & {
  children: React.ReactNode
  label: string
  name?: string
}

function TestRadioGroup<Value = string>({
  children,
  label,
  name = 'radioField',
  ...props
}: TestRadioGroupProps<Value>) {
  return (
    <Field name={name}>
      <Fieldset render={<RadioGroup<Value> {...props} />}>
        <FieldsetLegend>{label}</FieldsetLegend>
        {children}
      </Fieldset>
    </Field>
  )
}

type TestRadioOptionProps = RadioProps & {
  children: React.ReactNode
}

function TestRadioOption({ children, ...props }: TestRadioOptionProps) {
  return (
    <FieldItem>
      <FieldLabel>
        <Radio {...props} />
        {children}
      </FieldLabel>
    </FieldItem>
  )
}

function RadioTypeExamples() {
  return (
    <RadioGroup<boolean> value={true} onValueChange={() => {}}>
      <Radio<boolean> value={true} />
      <RadioItem<boolean> value={false} />
      {/* @ts-expect-error boolean radio items should not accept string values */}
      <Radio<boolean> value="true" />
      {/* @ts-expect-error boolean radio items should not accept string values */}
      <RadioItem<boolean> value="false" />
    </RadioGroup>
  )
}

void RadioTypeExamples

describe('RadioGroup', () => {
  it('should manage a controlled single selection', async () => {
    function StorageDemo() {
      const [value, setValue] = React.useState('ssd')

      return (
        <TestRadioGroup value={value} onValueChange={setValue} label="Storage type">
          <TestRadioOption value="ssd">SSD</TestRadioOption>
          <TestRadioOption value="hdd">HDD</TestRadioOption>
        </TestRadioGroup>
      )
    }

    const screen = await render(<StorageDemo />)

    await expect
      .element(screen.getByRole('radio', { name: 'SSD' }))
      .toHaveAttribute('aria-checked', 'true')

    await screen.getByRole('radio', { name: 'HDD' }).click()

    await vi.waitFor(async () => {
      await expect
        .element(screen.getByRole('radio', { name: 'SSD' }))
        .toHaveAttribute('aria-checked', 'false')
      await expect
        .element(screen.getByRole('radio', { name: 'HDD' }))
        .toHaveAttribute('aria-checked', 'true')
    })
  })

  it('should compose with Dify UI Field and Fieldset without losing labels', async () => {
    const onValueChange = vi.fn()
    const screen = await render(
      <TestRadioGroup value="ssd" onValueChange={onValueChange} label="Storage type">
        <TestRadioOption value="ssd">SSD</TestRadioOption>
        <TestRadioOption value="hdd">HDD</TestRadioOption>
      </TestRadioGroup>,
    )

    await expect
      .element(screen.getByRole('radiogroup', { name: 'Storage type' }))
      .toBeInTheDocument()

    const hdd = screen.getByRole('radio', { name: 'HDD' })
    await expect.element(hdd).toHaveAttribute('aria-checked', 'false')

    await hdd.click()

    expect(onValueChange).toHaveBeenCalledTimes(1)
    expect(onValueChange.mock.calls[0]?.[0]).toBe('hdd')
  })
})

describe('Radio', () => {
  it('should render unchecked and checked radios with Base UI semantics', async () => {
    const screen = await render(
      <TestRadioGroup defaultValue="ssd" label="Storage type">
        <TestRadioOption value="ssd">SSD</TestRadioOption>
        <TestRadioOption value="hdd">HDD</TestRadioOption>
      </TestRadioGroup>,
    )

    const ssd = screen.getByRole('radio', { name: 'SSD' })
    const hdd = screen.getByRole('radio', { name: 'HDD' })

    await expect.element(ssd).toHaveAttribute('aria-checked', 'true')
    await expect.element(ssd).toHaveAttribute('data-checked', '')
    await expect.element(hdd).toHaveAttribute('aria-checked', 'false')
    await expect.element(hdd).toHaveAttribute('data-unchecked', '')
  })

  it('should call onValueChange and update uncontrolled state when selected', async () => {
    const onValueChange = vi.fn()
    const screen = await render(
      <TestRadioGroup defaultValue="ssd" label="Storage type" onValueChange={onValueChange}>
        <TestRadioOption value="ssd">SSD</TestRadioOption>
        <TestRadioOption value="hdd">HDD</TestRadioOption>
      </TestRadioGroup>,
    )

    await screen.getByRole('radio', { name: 'HDD' }).click()

    expect(onValueChange).toHaveBeenCalledTimes(1)
    expect(onValueChange.mock.calls[0]?.[0]).toBe('hdd')
    await expect
      .element(screen.getByRole('radio', { name: 'HDD' }))
      .toHaveAttribute('aria-checked', 'true')
  })

  it('should expose disabled semantics', async () => {
    const screen = await render(
      <TestRadioGroup defaultValue="ssd" label="Storage type">
        <TestRadioOption value="ssd">SSD</TestRadioOption>
        <TestRadioOption value="hdd" disabled>
          HDD
        </TestRadioOption>
      </TestRadioGroup>,
    )

    const hdd = screen.getByRole('radio', { name: 'HDD' })
    await expect.element(hdd).toHaveAttribute('data-disabled', '')
    await expect.element(hdd).toHaveAttribute('aria-disabled', 'true')
    await expect.element(hdd).toHaveAttribute('aria-checked', 'false')
  })

  it('should keep read-only radios unchanged on hover and click', async () => {
    const screen = await render(
      <TestRadioGroup readOnly defaultValue="ssd" label="Storage type">
        <TestRadioOption value="ssd">SSD</TestRadioOption>
        <TestRadioOption value="hdd">HDD</TestRadioOption>
      </TestRadioGroup>,
    )

    for (const name of ['SSD', 'HDD']) {
      const radio = screen.getByRole('radio', { name })
      const style = getComputedStyle(radio.element())
      const resting = [style.backgroundColor, style.borderColor]
      await userEvent.hover(radio)
      expect([style.backgroundColor, style.borderColor]).toEqual(resting)
      expect(style.cursor).toBe('default')
    }
    await screen.getByRole('radio', { name: 'HDD' }).click()
    await expect
      .element(screen.getByRole('radio', { name: 'SSD' }))
      .toHaveAttribute('aria-checked', 'true')
  })

  it('should submit the selected group value through the hidden input', async () => {
    const screen = await render(
      <form>
        <TestRadioGroup defaultValue="ssd" label="Storage type" name="storageType">
          <TestRadioOption value="ssd">SSD</TestRadioOption>
          <TestRadioOption value="hdd">HDD</TestRadioOption>
        </TestRadioGroup>
      </form>,
    )
    const form = screen.container.querySelector<HTMLFormElement>('form')
    expect(form).not.toBeNull()
    if (!form) return

    const data = new FormData(form)

    expect(data.get('storageType')).toBe('ssd')
  })

  it('should support custom items with a visual RadioControl', async () => {
    const screen = await render(
      <RadioGroup defaultValue="card" aria-label="Card choice">
        <RadioItem value="card" nativeButton render={<button type="button" />}>
          <span>Card option</span>
          <RadioControl />
        </RadioItem>
      </RadioGroup>,
    )

    await expect
      .element(screen.getByRole('radio', { name: 'Card option' }))
      .toHaveAttribute('data-checked', '')
  })
})

describe('RadioSkeleton', () => {
  it('should render a visual placeholder without radio semantics', async () => {
    const screen = await render(<RadioSkeleton />)

    expect(screen.container.querySelector('[role="radio"]')).not.toBeInTheDocument()
  })
})

it('resolves Radio classes again when selection changes', async () => {
  const screen = await render(
    <RadioGroup defaultValue="a">
      <Radio
        value="a"
        aria-label="Option A"
        className={(state) => (state.checked ? 'opacity-50' : 'opacity-100')}
      />
      <Radio value="b" aria-label="Option B" />
    </RadioGroup>,
  )

  await expect
    .element(screen.getByRole('radio', { name: 'Option A' }))
    .toHaveStyle({ opacity: '0.5' })
  await screen.getByRole('radio', { name: 'Option B' }).click()
  await expect
    .element(screen.getByRole('radio', { name: 'Option A' }))
    .toHaveStyle({ opacity: '1' })
})

describe('accessibility', () => {
  it('has no axe violations across radio rows, option cards, disabled, read-only, and skeleton in light and dark themes', async () => {
    await expectA11yThemes(() => (
      <div className="grid w-96 gap-4">
        <Field name="retrievalIndex">
          <Fieldset
            render={<RadioGroup defaultValue="vector" className="flex-col items-start gap-2" />}
          >
            <FieldsetLegend>Retrieval index</FieldsetLegend>
            <FieldItem>
              <FieldLabel className="flex items-center gap-2 system-sm-medium text-text-secondary">
                <Radio value="vector" />
                Vector storage
              </FieldLabel>
            </FieldItem>
            <FieldItem>
              <FieldLabel className="flex items-center gap-2 system-sm-medium text-text-secondary">
                <Radio value="keyword" />
                Keyword index
              </FieldLabel>
            </FieldItem>
          </Fieldset>
        </Field>
        <Field name="promptMode">
          <Fieldset
            render={<RadioGroup defaultValue="default" className="flex-col items-stretch gap-2" />}
          >
            <FieldsetLegend>Prompt mode</FieldsetLegend>
            <FieldItem>
              <RadioItem
                value="default"
                nativeButton
                render={<button type="button" />}
                className="w-full rounded-xl border border-components-option-card-option-border bg-components-option-card-option-bg p-3 text-start data-checked:border-components-option-card-option-selected-border data-checked:bg-components-option-card-option-selected-bg"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="system-sm-semibold text-text-primary">Default prompt</div>
                    <div className="mt-1 system-xs-regular text-text-secondary">
                      Use the built-in prompt for consistent output.
                    </div>
                  </div>
                  <RadioControl aria-hidden="true" />
                </div>
              </RadioItem>
            </FieldItem>
          </Fieldset>
        </Field>
        <Field name="disabledRadio">
          <Fieldset
            render={<RadioGroup defaultValue="a" disabled className="flex-col items-start gap-2" />}
          >
            <FieldsetLegend>Disabled options</FieldsetLegend>
            <FieldItem>
              <FieldLabel className="flex items-center gap-2 system-sm-medium text-text-secondary">
                <Radio value="a" />
                Disabled checked
              </FieldLabel>
            </FieldItem>
          </Fieldset>
        </Field>
        <div className="flex items-center gap-2 system-sm-medium text-text-secondary">
          <RadioSkeleton aria-hidden="true" />
          Skeleton
        </div>
      </div>
    ))
  })
})
