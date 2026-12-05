import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Button } from '../../button'
import { Field, FieldDescription, FieldError, FieldLabel } from '../../field'
import { IconButton } from '../../icon-button'
import { expectA11yThemes } from '../../internal/a11y-test'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '../../menu'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '../../popover'
import { InputGroup, InputGroupAddon, InputGroupInput } from '../index'

function InputGroupInputTypeExamples() {
  // @ts-expect-error InputGroupInput requires a native input host
  return <InputGroupInput render={<textarea />} />
}

void InputGroupInputTypeExamples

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
          <Button size="small" variant="tertiary" onClick={onCopy}>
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
          <Button size="small" variant="tertiary">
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
  it('supports a trailing copy action on a read-only input', async () => {
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    function CopyInputGroup() {
      const [copied, setCopied] = React.useState(false)
      const handleCopy = async () => {
        await navigator.clipboard.writeText('sk-test')
        setCopied(true)
      }
      return (
        <Field name="apiKey" className="w-80">
          <FieldLabel>API key</FieldLabel>
          <InputGroup>
            <InputGroupInput value="sk-test" readOnly />
            <InputGroupAddon align="inline-end">
              <Button
                type="button"
                size="small"
                variant="tertiary"
                onClick={() => void handleCopy()}
              >
                <span aria-live="polite">{copied ? 'Copied' : 'Copy'}</span>
              </Button>
            </InputGroupAddon>
          </InputGroup>
        </Field>
      )
    }

    try {
      const screen = await render(<CopyInputGroup />)
      const input = screen.getByRole('textbox', { name: 'API key' })
      await expect.element(input).toHaveValue('sk-test')
      await expect.element(input).toHaveAttribute('readonly')
      expect(input.element().getBoundingClientRect().width).toBeGreaterThan(0)

      await screen.getByRole('button', { name: 'Copy' }).click()
      expect(writeText).toHaveBeenCalledWith('sk-test')
      await expect.element(screen.getByRole('button', { name: 'Copied' })).toBeVisible()
    } finally {
      writeText.mockRestore()
    }
  })

  it('closes a trailing dropdown menu on selection and restores focus to its trigger', async () => {
    const screen = await render(
      <Field name="fileName" className="w-80">
        <FieldLabel>File name</FieldLabel>
        <InputGroup>
          <InputGroupInput defaultValue="report.md" />
          <InputGroupAddon align="inline-end">
            <Menu>
              <MenuTrigger
                render={
                  <IconButton size="md" aria-label="File actions">
                    <span aria-hidden="true" className="i-ri-more-fill size-4" />
                  </IconButton>
                }
              />
              <MenuContent side="bottom" align="end" sideOffset={8}>
                <MenuItem>Settings</MenuItem>
                <MenuItem>Copy path</MenuItem>
              </MenuContent>
            </Menu>
          </InputGroupAddon>
        </InputGroup>
      </Field>,
    )

    const trigger = screen.getByRole('button', { name: 'File actions' })
    await trigger.click()
    await screen.getByRole('menuitem', { name: 'Settings' }).click()

    await expect.element(screen.getByRole('menuitem', { name: 'Settings' })).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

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
              <Button type="button" size="small" variant="tertiary">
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
