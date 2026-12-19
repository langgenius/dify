import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Field, FieldDescription, FieldError, FieldLabel } from '../../field'
import { Input } from '../../input'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '../../popover'
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from '../index'

export function InputGroupInputTypeExamples() {
  // @ts-expect-error InputGroupInput requires a native input host
  return <InputGroupInput render={<textarea />} />
}

describe('InputGroup', () => {
  it('should project Field state onto the grouped surface', async () => {
    const screen = await render(
      <Field name="repositoryUrl" invalid>
        <FieldLabel>Repository URL</FieldLabel>
        <InputGroup data-testid="group">
          <InputGroupInput defaultValue="github.com/langgenius" />
          <InputGroupAddon>https://</InputGroupAddon>
        </InputGroup>
      </Field>,
    )

    const input = screen.getByRole('textbox', { name: 'Repository URL' })

    await expect.element(input).toHaveAttribute('aria-invalid', 'true')
    expect(getComputedStyle(input.element()).borderTopWidth).toBe('0px')
    expect(getComputedStyle(input.element()).backgroundColor).toBe('rgba(0, 0, 0, 0)')
  })

  it('should extend the input pointer surface through a static add-on', async () => {
    const screen = await render(
      <InputGroup>
        <InputGroupInput aria-label="Repository URL" />
        <InputGroupAddon>https://</InputGroupAddon>
      </InputGroup>,
    )

    await screen.getByText('https://').click()

    await expect.element(screen.getByRole('textbox', { name: 'Repository URL' })).toHaveFocus()
  })

  it('should let consumers cancel input pointer-surface behavior', async () => {
    const screen = await render(
      <InputGroup onMouseDown={(event) => event.preventDefault()}>
        <InputGroupInput aria-label="Repository URL" />
        <InputGroupAddon>https://</InputGroupAddon>
      </InputGroup>,
    )

    await screen.getByText('https://').click()

    await expect.element(screen.getByRole('textbox', { name: 'Repository URL' })).not.toHaveFocus()
  })

  it('should show keyboard focus on a read-only input', async () => {
    const screen = await render(
      <InputGroup data-testid="group">
        <InputGroupInput aria-label="API key" defaultValue="sk-test" readOnly />
      </InputGroup>,
    )
    const group = screen.getByTestId('group')
    const input = screen.getByRole('textbox', { name: 'API key' })
    const restingOutlineStyle = getComputedStyle(group.element()).outlineStyle

    await userEvent.keyboard('{Tab}')

    await expect.element(input).toHaveFocus()
    await expect
      .poll(() => getComputedStyle(group.element()).outlineStyle)
      .not.toBe(restingOutlineStyle)
  })

  it('should preserve an interactive add-on as the focus owner', async () => {
    const onCopy = vi.fn()
    const screen = await render(
      <InputGroup data-testid="group">
        <InputGroupInput aria-label="API key" defaultValue="sk-test" />
        <InputGroupAddon align="inline-end">
          <Button size="sm" variant="tertiary" onClick={onCopy}>
            Copy
          </Button>
        </InputGroupAddon>
      </InputGroup>,
    )

    const input = screen.getByRole('textbox', { name: 'API key' })
    const copyButton = screen.getByRole('button', { name: 'Copy' })
    const group = screen.getByTestId('group')
    const restingOutlineStyle = getComputedStyle(group.element()).outlineStyle

    await input.click()
    await expect
      .poll(() => getComputedStyle(group.element()).outlineStyle)
      .not.toBe(restingOutlineStyle)

    await copyButton.click()

    await expect.element(copyButton).toHaveFocus()
    await expect
      .poll(() => getComputedStyle(group.element()).outlineStyle)
      .toBe(restingOutlineStyle)
    expect(onCopy).toHaveBeenCalledTimes(1)
  })

  it('should not handle pointer events from portalled add-on content', async () => {
    const screen = await render(
      <InputGroup>
        <InputGroupInput aria-label="File name" />
        <InputGroupAddon align="inline-end">
          <Popover>
            <PopoverTrigger>More</PopoverTrigger>
            <PopoverContent>
              <PopoverTitle className="sr-only">File actions</PopoverTitle>
              <span>File details</span>
            </PopoverContent>
          </Popover>
        </InputGroupAddon>
      </InputGroup>,
    )

    await screen.getByRole('button', { name: 'More' }).click()
    const popup = screen.getByRole('dialog', { name: 'File actions' })
    await expect.element(popup).toHaveFocus()

    await screen.getByText('File details').click()

    await expect.element(popup).toHaveFocus()
    await expect.element(screen.getByRole('textbox', { name: 'File name' })).not.toHaveFocus()
  })

  it('should keep a visually leading interactive add-on after the input in focus order', async () => {
    const screen = await render(
      <InputGroup>
        <InputGroupInput aria-label="Amount" />
        <InputGroupAddon>
          <Button size="sm" variant="tertiary">
            Currency
          </Button>
        </InputGroupAddon>
      </InputGroup>,
    )

    const input = screen.getByRole('textbox', { name: 'Amount' })
    const addonButton = screen.getByRole('button', { name: 'Currency' })
    input.element().focus()

    await userEvent.keyboard('{Tab}')

    await expect.element(addonButton).toHaveFocus()
  })

  it('should propagate disabled and read-only states to add-ons', async () => {
    const screen = await render(
      <div className="grid gap-2">
        <InputGroup>
          <InputGroupInput aria-label="Enabled" defaultValue="abc" />
          <InputGroupAddon data-testid="enabled-addon">https://</InputGroupAddon>
        </InputGroup>
        <InputGroup>
          <InputGroupInput aria-label="Read-only" defaultValue="abc" readOnly />
          <InputGroupAddon data-testid="readonly-addon">https://</InputGroupAddon>
        </InputGroup>
        <InputGroup>
          <InputGroupInput aria-label="Disabled" defaultValue="abc" disabled />
          <InputGroupAddon data-testid="disabled-addon">https://</InputGroupAddon>
        </InputGroup>
      </div>,
    )

    const enabledAddon = getComputedStyle(screen.getByTestId('enabled-addon').element())
    const readonlyAddon = getComputedStyle(screen.getByTestId('readonly-addon').element())
    const disabledAddon = getComputedStyle(screen.getByTestId('disabled-addon').element())
    const disabledInput = getComputedStyle(
      screen.getByRole('textbox', { name: 'Disabled' }).element(),
    )

    expect(enabledAddon.cursor).toBe('text')
    expect(readonlyAddon.cursor).toBe('default')
    expect(disabledAddon.cursor).toBe('not-allowed')
    expect(disabledAddon.color).toBe(disabledInput.color)
    expect(disabledAddon.color).not.toBe(enabledAddon.color)
  })

  it('should apply hover surface only to enabled, unfocused, writable, valid inputs', async () => {
    const screen = await render(
      <div className="grid gap-2 p-4">
        <InputGroup data-testid="enabled-group">
          <InputGroupInput aria-label="Enabled" defaultValue="abc" />
        </InputGroup>
        <InputGroup data-testid="readonly-group">
          <InputGroupInput aria-label="Read-only" defaultValue="abc" readOnly />
        </InputGroup>
        <Field invalid>
          <InputGroup data-testid="invalid-group">
            <InputGroupInput aria-label="Invalid" defaultValue="abc" />
          </InputGroup>
        </Field>
        <InputGroup data-testid="disabled-group">
          <InputGroupInput aria-label="Disabled" defaultValue="abc" disabled />
        </InputGroup>
      </div>,
    )

    const enabledInput = screen.getByRole('textbox', { name: 'Enabled' })
    const enabledGroup = screen.getByTestId('enabled-group')
    const enabledStyle = getComputedStyle(enabledGroup.element())
    const enabledResting = [enabledStyle.backgroundColor, enabledStyle.borderTopColor]

    await userEvent.hover(enabledGroup)
    expect(enabledGroup.element().matches(':hover')).toBe(true)
    expect(enabledStyle.backgroundColor).not.toBe(enabledResting[0])
    expect(enabledStyle.borderTopColor).not.toBe(enabledResting[1])

    await userEvent.pointer({ coords: { x: -1, y: -1 } })
    expect(enabledGroup.element().matches(':hover')).toBe(false)
    ;(enabledInput.element() as HTMLInputElement).focus()
    await expect.element(enabledInput).toHaveFocus()
    const focusedSurface = [enabledStyle.backgroundColor, enabledStyle.borderTopColor]
    expect(focusedSurface[1]).toBe(enabledResting[1])

    await userEvent.hover(enabledGroup)
    expect(enabledGroup.element().matches(':hover')).toBe(true)
    expect([enabledStyle.backgroundColor, enabledStyle.borderTopColor]).toEqual(focusedSurface)

    for (const testId of ['readonly-group', 'invalid-group', 'disabled-group']) {
      const group = screen.getByTestId(testId)
      const style = getComputedStyle(group.element())
      const resting = [style.backgroundColor, style.borderTopColor]

      await userEvent.hover(group)
      expect(group.element().matches(':hover')).toBe(true)
      expect([style.backgroundColor, style.borderTopColor]).toEqual(resting)
    }
  })
})

describe('InputGroup invalid focus colors', () => {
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
              <InputGroup data-testid="invalid-surface">
                <InputGroupInput defaultValue="Invalid value" />
                <InputGroupAddon>suffix</InputGroupAddon>
              </InputGroup>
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

describe('InputGroup interactive flows', () => {
  it('associates FieldError as the accessible description when invalid', async () => {
    const screen = await render(
      <Field invalid className="w-80">
        <FieldLabel>Repository URL</FieldLabel>
        <InputGroup>
          <InputGroupInput defaultValue="invalid repository" />
          <InputGroupAddon className="pe-0">https://</InputGroupAddon>
        </InputGroup>
        <FieldError match>Please enter a valid repository URL.</FieldError>
      </Field>,
    )

    const input = screen.getByRole('textbox', { name: 'Repository URL' })
    await input.click()
    await expect.element(input).toHaveFocus()
    await expect.element(input).toHaveAttribute('aria-invalid', 'true')
    await expect.element(input).toHaveAccessibleDescription('Please enter a valid repository URL.')
  })
})

describe('prop: size', () => {
  it.each([
    { size: 'sm' as const, buttonSize: 20 },
    { size: 'md' as const, buttonSize: 20 },
    { size: 'lg' as const, buttonSize: 24 },
  ])('should size InputGroupButton from a $size group', async ({ size, buttonSize }) => {
    const screen = await render(
      <InputGroup size={size}>
        <InputGroupInput aria-label="Query" />
        <InputGroupAddon align="inline-end">
          <InputGroupButton aria-label="Clear">
            <span aria-hidden="true" className="i-ri-close-line size-4" />
          </InputGroupButton>
        </InputGroupAddon>
      </InputGroup>,
    )

    expect(
      screen.getByRole('button', { name: 'Clear' }).element().getBoundingClientRect().height,
    ).toBe(buttonSize)
  })

  it.each([{ size: 'sm' as const }, { size: 'md' as const }, { size: 'lg' as const }])(
    'should match a standalone Input of size $size in height and text position',
    async ({ size }) => {
      const screen = await render(
        <div className="grid w-80 gap-2">
          <Input size={size} aria-label="Standalone" />
          <InputGroup size={size} data-testid="group">
            <InputGroupInput aria-label="Grouped" />
          </InputGroup>
        </div>,
      )
      const standalone = screen.getByRole('textbox', { name: 'Standalone' }).element()
      const group = screen.getByTestId('group').element()
      const grouped = screen.getByRole('textbox', { name: 'Grouped' }).element()
      const textStart = (input: Element, surface: Element) =>
        input.getBoundingClientRect().left +
        Number.parseFloat(getComputedStyle(input).borderInlineStartWidth) +
        Number.parseFloat(getComputedStyle(input).paddingInlineStart) -
        surface.getBoundingClientRect().left

      expect(group.getBoundingClientRect().height).toBe(standalone.getBoundingClientRect().height)
      expect(textStart(grouped, group)).toBe(textStart(standalone, standalone))
      expect(getComputedStyle(grouped).fontSize).toBe(getComputedStyle(standalone).fontSize)
    },
  )

  it('should shrink addon icons in the small group', async () => {
    const screen = await render(
      <div>
        <InputGroup size="sm">
          <InputGroupInput aria-label="Small" />
          <InputGroupAddon>
            <span
              data-testid="small-icon"
              className="i-dify-ui-ri-search-line size-4"
              aria-hidden="true"
            />
          </InputGroupAddon>
        </InputGroup>
        <InputGroup>
          <InputGroupInput aria-label="Medium" />
          <InputGroupAddon>
            <span
              data-testid="medium-icon"
              className="i-dify-ui-ri-search-line size-4"
              aria-hidden="true"
            />
          </InputGroupAddon>
        </InputGroup>
      </div>,
    )
    const width = (testId: string) =>
      screen.getByTestId(testId).element().getBoundingClientRect().width

    expect(width('small-icon')).toBe(14)
    expect(width('medium-icon')).toBe(16)
  })
})

describe('accessibility', () => {
  it('has no axe violations across prefix, action, and invalid states in light and dark themes', async () => {
    await expectA11yThemes(() => (
      <div className="grid w-80 gap-4">
        <Field name="repositoryUrl">
          <FieldLabel>Repository URL</FieldLabel>
          <InputGroup>
            <InputGroupInput placeholder="github.com/langgenius/dify" />
            <InputGroupAddon className="pe-0">https://</InputGroupAddon>
          </InputGroup>
          <FieldDescription>Fixed prefix is not part of the input value.</FieldDescription>
        </Field>
        <Field name="apiKey">
          <FieldLabel>API key</FieldLabel>
          <InputGroup>
            <InputGroupInput value="sk-test" readOnly />
            <InputGroupAddon align="inline-end">
              <Button type="button" size="sm" variant="tertiary">
                Copy
              </Button>
            </InputGroupAddon>
          </InputGroup>
        </Field>
        <Field name="invalidUrl" invalid>
          <FieldLabel>Invalid URL</FieldLabel>
          <InputGroup>
            <InputGroupInput defaultValue="invalid repository" />
            <InputGroupAddon className="pe-0">https://</InputGroupAddon>
          </InputGroup>
          <FieldError match>Please enter a valid repository URL.</FieldError>
        </Field>
      </div>
    ))
  })
})
