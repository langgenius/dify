import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Field, FieldLabel } from '../../field'
import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteEmpty,
  AutocompleteIcon,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteItemIndicator,
  AutocompleteItemText,
  AutocompleteList,
  AutocompletePopup,
  AutocompletePortal,
  AutocompletePositioner,
  AutocompleteStatus,
  AutocompleteTrigger,
} from '../index'

const renderWithSafeViewport = (ui: React.ReactNode) =>
  render(<div style={{ minHeight: '100vh', minWidth: '100vw', padding: '240px' }}>{ui}</div>)

const asHTMLElement = (element: HTMLElement | SVGElement) => element as HTMLElement

const renderAutocomplete = ({
  children,
  open = false,
  defaultValue = 'workflow',
  readOnly = false,
}: {
  children?: React.ReactNode
  open?: boolean
  defaultValue?: string
  readOnly?: boolean
} = {}) =>
  renderWithSafeViewport(
    <Autocomplete
      open={open}
      readOnly={readOnly}
      defaultValue={defaultValue}
      items={['workflow', 'dataset']}
    >
      {children ?? (
        <React.Fragment>
          <AutocompleteInputGroup data-testid="input-group">
            <AutocompleteInput aria-label="Search suggestions" data-testid="input" />
            <AutocompleteClear data-testid="clear" />
            <AutocompleteTrigger data-testid="trigger" />
          </AutocompleteInputGroup>
          <AutocompletePortal>
            <AutocompletePositioner role="group" aria-label="autocomplete positioner">
              <AutocompletePopup role="dialog" aria-label="autocomplete popup">
                <AutocompleteStatus data-testid="status">2 suggestions</AutocompleteStatus>
                <AutocompleteList role="listbox" aria-label="autocomplete list" data-testid="list">
                  <AutocompleteItem value="workflow">
                    <AutocompleteItemText>Workflow</AutocompleteItemText>
                    <AutocompleteItemIndicator />
                  </AutocompleteItem>
                  <AutocompleteItem value="dataset">
                    <AutocompleteItemText>Dataset</AutocompleteItemText>
                  </AutocompleteItem>
                </AutocompleteList>
                <AutocompleteEmpty data-testid="empty">No suggestions</AutocompleteEmpty>
              </AutocompletePopup>
            </AutocompletePositioner>
          </AutocompletePortal>
        </React.Fragment>
      )}
    </Autocomplete>,
  )

describe('Autocomplete wrappers', () => {
  describe('Input group and input', () => {
    it('should show the compound focus surface when keyboard users enter without Field', async () => {
      const screen = await renderAutocomplete()
      const inputGroup = screen.getByTestId('input-group')
      const input = screen.getByTestId('input')
      const restingOutlineStyle = getComputedStyle(inputGroup.element()).outlineStyle

      await userEvent.keyboard('{Tab}')

      await expect.element(input).toHaveFocus()
      await expect
        .poll(() => getComputedStyle(inputGroup.element()).outlineStyle)
        .not.toBe(restingOutlineStyle)
    })

    it('should disable autocomplete and expose placeholder and required state', async () => {
      const screen = await renderAutocomplete({
        children: (
          <AutocompleteInputGroup>
            <AutocompleteInput
              aria-label="Search suggestions"

              placeholder="Find a resource"
              required
            />
          </AutocompleteInputGroup>
        ),
      })

      await expect
        .element(screen.getByRole('combobox', { name: 'Search suggestions' }))
        .toHaveAttribute('autocomplete', 'off')
      await expect
        .element(screen.getByRole('combobox', { name: 'Search suggestions' }))
        .toHaveAttribute('placeholder', 'Find a resource')
      await expect
        .element(screen.getByRole('combobox', { name: 'Search suggestions' }))
        .toBeRequired()
    })

    it('should not inject input-only attributes into a custom textarea', async () => {
      const screen = await renderAutocomplete({
        children: (
          <AutocompleteInputGroup>
            <AutocompleteInput aria-label="Search suggestions" render={<textarea />} />
          </AutocompleteInputGroup>
        ),
      })

      await expect.element(screen.getByLabelText('Search suggestions')).not.toHaveAttribute('type')
    })

    it.each([
      { size: 'sm', fontOrder: -1, controlOrder: -1 },
      { size: 'lg', fontOrder: 1, controlOrder: 0 },
    ] as const)(
      'should size the input and controls from a $size input group',
      async ({ size, fontOrder, controlOrder }) => {
        const screen = await render(
          <React.Fragment>
            <Autocomplete items={['workflow']} defaultValue="workflow">
              <AutocompleteInputGroup>
                <AutocompleteInput aria-label="Medium autocomplete" />
                <AutocompleteClear aria-label="Clear medium autocomplete" />
                <AutocompleteTrigger aria-label="Open medium autocomplete" />
              </AutocompleteInputGroup>
            </Autocomplete>
            <Autocomplete items={['workflow']} defaultValue="workflow">
              <AutocompleteInputGroup size={size} data-testid="sized-group">
                <AutocompleteInput aria-label="Sized autocomplete" />
                <AutocompleteClear aria-label="Clear sized autocomplete" />
                <AutocompleteTrigger aria-label="Open sized autocomplete" />
              </AutocompleteInputGroup>
            </Autocomplete>
          </React.Fragment>,
        )
        const group = screen.getByTestId('sized-group').element()
        const fontSize = (name: string) =>
          Number.parseFloat(
            getComputedStyle(screen.getByRole('combobox', { name }).element()).fontSize,
          )
        const width = (name: string) =>
          screen.getByRole('button', { name }).element().getBoundingClientRect().width

        expect(group.getBoundingClientRect().height).toBe(
          Number.parseFloat(getComputedStyle(group).minHeight),
        )
        expect(Math.sign(fontSize('Sized autocomplete') - fontSize('Medium autocomplete'))).toBe(
          fontOrder,
        )
        expect(
          Math.sign(width('Clear sized autocomplete') - width('Clear medium autocomplete')),
        ).toBe(controlOrder)
        expect(
          Math.sign(width('Open sized autocomplete') - width('Open medium autocomplete')),
        ).toBe(controlOrder)
      },
    )
  })

  describe('Controls', () => {
    it('should keep the popup trigger and hide clear when read-only', async () => {
      const screen = await renderAutocomplete({ readOnly: true })

      await expect.element(screen.getByTestId('trigger')).toBeVisible()
      await expect.element(screen.getByTestId('clear')).not.toBeVisible()
    })

    it('should provide fallback aria labels and decorative icons when labels are omitted', async () => {
      const screen = await renderAutocomplete()

      await expect
        .element(screen.getByRole('button', { name: 'Clear autocomplete' }))
        .toHaveAttribute('type', 'button')
      await expect
        .element(screen.getByRole('button', { name: 'Open autocomplete suggestions' }))
        .toHaveAttribute('type', 'button')
    })

    it('should omit type when clear and trigger render as non-native buttons', async () => {
      const screen = await renderAutocomplete({
        children: (
          <AutocompleteInputGroup>
            <AutocompleteInput aria-label="Search suggestions" />
            <AutocompleteClear nativeButton={false} render={<span />} />
            <AutocompleteTrigger data-testid="trigger" nativeButton={false} render={<span />} />
          </AutocompleteInputGroup>
        ),
      })

      const clear = screen.getByRole('button', { name: 'Clear autocomplete' })
      const trigger = screen.getByTestId('trigger')

      expect(clear.element().tagName).toBe('SPAN')
      await expect.element(clear).toHaveAttribute('role', 'button')
      await expect.element(clear).not.toHaveAttribute('type')

      expect(trigger.element().tagName).toBe('SPAN')
      await expect.element(trigger).toHaveAttribute('aria-label', 'Open autocomplete suggestions')
      await expect.element(trigger).not.toHaveAttribute('type')
    })

    it('should preserve explicit labels and custom children', async () => {
      const screen = await renderAutocomplete({
        children: (
          <AutocompleteInputGroup>
            <AutocompleteInput aria-label="Search suggestions" />
            <AutocompleteClear aria-label="Reset search">
              <span data-testid="custom-clear">reset</span>
            </AutocompleteClear>
            <AutocompleteTrigger aria-label="Show suggestions">
              <span data-testid="custom-trigger">open</span>
            </AutocompleteTrigger>
          </AutocompleteInputGroup>
        ),
      })

      expect(screen.getByRole('button', { name: 'Reset search' }).element()).toContainElement(
        screen.getByTestId('custom-clear').element(),
      )
      expect(screen.getByRole('button', { name: 'Show suggestions' }).element()).toContainElement(
        screen.getByTestId('custom-trigger').element(),
      )
    })

    it('should rely on aria-labelledby when provided instead of injecting fallback labels', async () => {
      const screen = await renderAutocomplete({
        children: (
          <React.Fragment>
            <span id="clear-label">Clear from label</span>
            <span id="trigger-label">Trigger from label</span>
            <AutocompleteInputGroup>
              <AutocompleteInput aria-label="Search suggestions" />
              <AutocompleteClear aria-labelledby="clear-label" />
              <AutocompleteTrigger aria-labelledby="trigger-label" />
            </AutocompleteInputGroup>
          </React.Fragment>
        ),
      })

      await expect
        .element(screen.getByRole('button', { name: 'Clear from label' }))
        .not.toHaveAttribute('aria-label')
      await expect
        .element(screen.getByRole('button', { name: 'Trigger from label' }))
        .not.toHaveAttribute('aria-label')
    })

    it('should render AutocompleteIcon with default chevron, support custom children, and react to open trigger state', async () => {
      const screen = await renderWithSafeViewport(
        <React.Fragment>
          <Autocomplete items={['workflow', 'dataset']} defaultValue="">
            <AutocompleteInputGroup>
              <AutocompleteInput aria-label="Search suggestions" />
              <AutocompleteTrigger aria-label="Toggle suggestions">
                <AutocompleteIcon />
              </AutocompleteTrigger>
            </AutocompleteInputGroup>
            <AutocompletePortal>
              <AutocompletePositioner>
                <AutocompletePopup>
                  <AutocompleteList>
                    <AutocompleteItem value="workflow">Workflow</AutocompleteItem>
                  </AutocompleteList>
                </AutocompletePopup>
              </AutocompletePositioner>
            </AutocompletePortal>
          </Autocomplete>
          <Autocomplete items={['workflow']} defaultValue="">
            <AutocompleteInputGroup>
              <AutocompleteInput aria-label="Custom icon search" />
              <AutocompleteTrigger aria-label="Custom toggle">
                <AutocompleteIcon>
                  <span data-testid="custom-autocomplete-icon">+</span>
                </AutocompleteIcon>
              </AutocompleteTrigger>
            </AutocompleteInputGroup>
          </Autocomplete>
        </React.Fragment>,
      )

      const trigger = screen.getByRole('button', { name: 'Toggle suggestions' })
      const triggerElement = trigger.element()
      const icon = triggerElement.querySelector(
        '[data-dify-autocomplete-icon]',
      ) as HTMLElement | null

      expect(icon).not.toBeNull()
      expect(icon).toHaveAttribute('aria-hidden', 'true')
      expect(icon?.querySelector('.i-dify-ui-ri-arrow-down-s-line')).not.toBeNull()

      const restingColor = getComputedStyle(icon!).color
      await trigger.click()
      await expect.poll(() => triggerElement.hasAttribute('data-popup-open')).toBe(true)
      await expect.poll(() => getComputedStyle(icon!).color).not.toBe(restingColor)

      await userEvent.keyboard('{Escape}')
      await expect.poll(() => triggerElement.hasAttribute('data-popup-open')).toBe(false)

      const customTrigger = screen.getByRole('button', { name: 'Custom toggle' }).element()
      expect(customTrigger.querySelector('.i-dify-ui-ri-arrow-down-s-line')).toBeNull()
      await expect.element(screen.getByTestId('custom-autocomplete-icon')).toBeVisible()
    })
  })

  describe('Content and options', () => {
    it('should keep the status visible and scroll the list in a short viewport', async () => {
      const popupRef = React.createRef<HTMLDivElement>()
      const longOptions = Array.from({ length: 30 }, (_, index) => `Suggestion ${index + 1}`)
      const originalViewport = {
        height: window.innerHeight,
        width: window.innerWidth,
      }

      await page.viewport(800, 360)

      try {
        const screen = await render(
          <div style={{ padding: 16 }}>
            <Autocomplete open items={longOptions}>
              <AutocompleteInputGroup>
                <AutocompleteInput aria-label="Search" />
              </AutocompleteInputGroup>
              <AutocompletePortal>
                <AutocompletePositioner>
                  <AutocompletePopup ref={popupRef}>
                    <AutocompleteStatus>30 suggestions</AutocompleteStatus>
                    <AutocompleteList<string>>
                      {(item) => (
                        <AutocompleteItem key={item} value={item}>
                          {item}
                        </AutocompleteItem>
                      )}
                    </AutocompleteList>
                  </AutocompletePopup>
                </AutocompletePositioner>
              </AutocompletePortal>
            </Autocomplete>
          </div>,
        )

        const status = screen.getByText('30 suggestions')
        const list = screen.getByRole('listbox')
        await expect.element(list).toBeVisible()
        await vi.waitFor(() => {
          const popupBounds = popupRef.current!.getBoundingClientRect()
          const statusBounds = status.element().getBoundingClientRect()

          expect(window.innerHeight).toBe(360)
          expect(popupBounds.top).toBeGreaterThanOrEqual(0)
          expect(popupBounds.bottom).toBeLessThanOrEqual(window.innerHeight)
          expect(statusBounds.top).toBeGreaterThanOrEqual(popupBounds.top)
          expect(statusBounds.bottom).toBeLessThanOrEqual(popupBounds.bottom)
          expect(list.element().scrollHeight).toBeGreaterThan(list.element().clientHeight)
          expect(popupRef.current!.scrollHeight).toBeLessThanOrEqual(popupRef.current!.clientHeight)
        })
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should use default overlay placement', async () => {
      const screen = await renderAutocomplete({ open: true })

      await expect
        .element(screen.getByRole('group', { name: 'autocomplete positioner' }))
        .toHaveAttribute('data-side', 'bottom')
      await expect
        .element(screen.getByRole('group', { name: 'autocomplete positioner' }))
        .toHaveAttribute('data-align', 'start')
    })

    it('should apply custom placement and popup props to their owning parts', async () => {
      const onPopupClick = vi.fn()
      const screen = await renderWithSafeViewport(
        <Autocomplete open defaultValue="workflow" items={['workflow']}>
          <AutocompleteInputGroup>
            <AutocompleteInput aria-label="Search suggestions" />
          </AutocompleteInputGroup>
          <AutocompletePortal>
            <AutocompletePositioner
              side="top"
              align="end"
              sideOffset={12}
              alignOffset={6}
              role="group"
              aria-label="autocomplete positioner"
            >
              <AutocompletePopup
                role="dialog"
                aria-label="autocomplete popup"
                onClick={onPopupClick}
              >
                <AutocompleteList role="listbox" aria-label="autocomplete list">
                  <AutocompleteItem value="workflow">
                    <AutocompleteItemText>Workflow</AutocompleteItemText>
                  </AutocompleteItem>
                </AutocompleteList>
              </AutocompletePopup>
            </AutocompletePositioner>
          </AutocompletePortal>
        </Autocomplete>,
      )

      await screen.getByRole('dialog', { name: 'autocomplete popup' }).click()

      await expect
        .element(screen.getByRole('group', { name: 'autocomplete positioner' }))
        .toHaveAttribute('data-side', 'top')
      expect(onPopupClick).toHaveBeenCalledTimes(1)
    })

    it('should navigate function-rendered items with arrow keys', async () => {
      const screen = await renderWithSafeViewport(
        <Autocomplete open defaultValue="" items={['workflow', 'dataset', 'app']}>
          <AutocompleteInputGroup>
            <AutocompleteInput aria-label="Search resources" />
          </AutocompleteInputGroup>
          <AutocompletePortal>
            <AutocompletePositioner>
              <AutocompletePopup>
                <AutocompleteList<string>>
                  {(item) => (
                    <AutocompleteItem key={item} value={item}>
                      <AutocompleteItemText>{item}</AutocompleteItemText>
                    </AutocompleteItem>
                  )}
                </AutocompleteList>
              </AutocompletePopup>
            </AutocompletePositioner>
          </AutocompletePortal>
        </Autocomplete>,
      )

      const input = asHTMLElement(
        screen.getByRole('combobox', { name: 'Search resources' }).element(),
      )

      input.focus()
      input.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }),
      )
      await expect
        .element(screen.getByRole('option', { name: 'workflow' }))
        .toHaveAttribute('data-highlighted')

      input.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }),
      )

      await expect
        .element(screen.getByRole('option', { name: 'dataset' }))
        .toHaveAttribute('data-highlighted')
    })
  })

  describe('accessibility', () => {
    it('has no axe violations with the autocomplete popup open across light and dark themes', async () => {
      await expectA11yThemes({
        render: () => (
          <Field name="searchTags" className="w-80">
            <FieldLabel>Search tags</FieldLabel>
            <Autocomplete items={['feature', 'fix', 'docs']} defaultValue="" openOnInputClick>
              <AutocompleteInputGroup>
                <AutocompleteInput placeholder="Search tags…" />
                <AutocompleteClear />
                <AutocompleteTrigger />
              </AutocompleteInputGroup>
              <AutocompletePortal>
                <AutocompletePositioner>
                  <AutocompletePopup data-testid="autocomplete-a11y-popup">
                    <AutocompleteList<string>>
                      {(item) => (
                        <AutocompleteItem key={item} value={item}>
                          <AutocompleteItemText>{item}</AutocompleteItemText>
                          <AutocompleteItemIndicator />
                        </AutocompleteItem>
                      )}
                    </AutocompleteList>
                    <AutocompleteEmpty>No tags found</AutocompleteEmpty>
                  </AutocompletePopup>
                </AutocompletePositioner>
              </AutocompletePortal>
            </Autocomplete>
          </Field>
        ),
        play: async ({ screen }) => {
          await screen.getByRole('combobox', { name: 'Search tags' }).click()
          const popup = screen.getByTestId('autocomplete-a11y-popup')
          await expect.element(popup).toBeVisible()
          await expect.poll(() => Number(getComputedStyle(popup.element()).opacity)).toBe(1)
        },
      })
    })
  })
})
