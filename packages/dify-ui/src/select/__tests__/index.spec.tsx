import type {
  SelectContentProps,
  SelectProps,
  SelectTriggerProps,
} from '@langgenius/dify-ui/select'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Field, FieldError } from '../../field'
import { Form } from '../../form'
import {
  Select,
  SelectClear,
  SelectContent,
  SelectEmpty,
  SelectFilterProvider,
  SelectGroup,
  SelectGroupLabel,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '../index'

export function SelectTypeExamples() {
  return (
    <Select<string, true> multiple>
      <SelectValue<string, true>>
        {(selectedValue) => {
          // @ts-expect-error multiple value render state is read-only
          if (selectedValue) selectedValue[0] = 'seattle'
          return selectedValue?.join(', ') ?? ''
        }}
      </SelectValue>
    </Select>
  )
}

const renderWithSafeViewport = (ui: React.ReactNode) =>
  render(<div style={{ minHeight: '100vh', minWidth: '100vw', padding: '240px' }}>{ui}</div>)

const renderOpenSelect = ({
  rootProps = {},
  triggerProps = {},
  contentProps = {},
  onValueChange,
}: {
  rootProps?: SelectProps<string>
  triggerProps?: SelectTriggerProps
  contentProps?: Omit<SelectContentProps, 'children'>
  onValueChange?: (value: string | null) => void
} = {}) => {
  return renderWithSafeViewport(
    <Select open defaultValue="seattle" onValueChange={onValueChange} {...rootProps}>
      <SelectTrigger aria-label="city select" {...triggerProps}>
        <SelectValue />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent {...contentProps}>
        <SelectItem value="seattle">
          <SelectItemText>Seattle</SelectItemText>
          <SelectItemIndicator />
        </SelectItem>
        <SelectItem value="new-york">
          <SelectItemText>New York</SelectItemText>
          <SelectItemIndicator />
        </SelectItem>
      </SelectContent>
    </Select>,
  )
}

describe('Select wrappers', () => {
  describe('Select root integration', () => {
    it('should submit the hidden input value and preserve autocomplete hints inside a form', async () => {
      const screen = await render(
        <form aria-label="profile form">
          <Select defaultValue="seattle" name="city" autoComplete="address-level2">
            <SelectTrigger aria-label="city select">
              <SelectValue />
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="seattle">
                <SelectItemText>Seattle</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
              <SelectItem value="new-york">
                <SelectItemText>New York</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            </SelectContent>
          </Select>
        </form>,
      )

      const hiddenInput = screen.container.querySelector('input[name="city"]')
      const form = screen.getByRole('form', { name: 'profile form' }).element() as HTMLFormElement

      expect(hiddenInput).toHaveAttribute('autocomplete', 'address-level2')
      expect(new FormData(form).get('city')).toBe('seattle')
    })

    it('should expose a controlled null value to a typed multiple value renderer', async () => {
      const screen = await renderWithSafeViewport(
        <Select<string, true> multiple value={null}>
          <SelectTrigger aria-label="city select">
            <SelectValue<string, true>>
              {(selectedValue) =>
                selectedValue === null ? 'No cities selected' : selectedValue.join(', ')
              }
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectItem<string> value="seattle">
              <SelectItemText>Seattle</SelectItemText>
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      await expect.element(screen.getByText('No cities selected')).toBeInTheDocument()
    })
  })

  describe('SelectTrigger', () => {
    it('should use SelectLabel as the trigger accessible name', async () => {
      const screen = await renderWithSafeViewport(
        <Select defaultValue="seattle">
          <SelectLabel>City</SelectLabel>
          <SelectTrigger>
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="seattle">
              <SelectItemText>Seattle</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      await expect.element(screen.getByRole('combobox', { name: 'City' })).toBeInTheDocument()
    })

    it('should forward native trigger props when trigger props are provided', async () => {
      const screen = await renderOpenSelect({
        triggerProps: {
          'aria-label': 'Choose option',
          disabled: true,
        },
      })

      await expect.element(screen.getByRole('combobox', { name: 'Choose option' })).toBeDisabled()
    })

    it('should expose disabled state via data attributes when disabled', async () => {
      const screen = await renderOpenSelect({
        triggerProps: { disabled: true },
      })

      await expect
        .element(screen.getByRole('combobox', { name: 'city select' }))
        .toHaveAttribute('data-disabled')
    })

    it('should expose readonly state via data attributes when Root is readOnly', async () => {
      const screen = await renderOpenSelect({
        rootProps: { readOnly: true },
      })
      const trigger = screen.getByRole('combobox', { name: 'city select' })

      await expect.element(trigger).toHaveAttribute('data-readonly')
      expect(
        getComputedStyle(trigger.element().querySelector('.i-dify-ui-ri-arrow-down-s-line')!)
          .display,
      ).not.toBe('none')
    })

    it('should render no icon when SelectIcon is omitted', async () => {
      const screen = await renderWithSafeViewport(
        <Select defaultValue="seattle">
          <SelectTrigger aria-label="city select">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="seattle">
              <SelectItemText>Seattle</SelectItemText>
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      const trigger = screen.getByRole('combobox', { name: 'city select' }).element()
      expect(trigger.querySelector('[data-dify-select-icon]')).toBeNull()
      expect(trigger.querySelector('.i-dify-ui-ri-arrow-down-s-line')).toBeNull()
    })
  })

  describe('SelectIcon', () => {
    it('should render the default chevron icon with the dify select icon attribute', async () => {
      const screen = await renderOpenSelect()
      const trigger = screen.getByRole('combobox', { name: 'city select' }).element()
      const icon = trigger.querySelector('[data-dify-select-icon]')

      expect(icon).not.toBeNull()
      expect(icon).toHaveAttribute('aria-hidden', 'true')
      expect(icon?.querySelector('.i-dify-ui-ri-arrow-down-s-line')).not.toBeNull()
    })

    it('should replace the default chevron when custom children are provided', async () => {
      const screen = await renderWithSafeViewport(
        <Select defaultValue="seattle">
          <SelectTrigger aria-label="city select">
            <SelectValue />
            <SelectIcon>
              <span data-testid="custom-select-icon">+</span>
            </SelectIcon>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="seattle">
              <SelectItemText>Seattle</SelectItemText>
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      const trigger = screen.getByRole('combobox', { name: 'city select' }).element()
      expect(trigger.querySelector('.i-dify-ui-ri-arrow-down-s-line')).toBeNull()
      await expect.element(screen.getByTestId('custom-select-icon')).toBeVisible()
    })
  })

  describe('SelectValue', () => {
    it('should apply truncation layout styles and merge string and callback classNames', async () => {
      const screen = await renderWithSafeViewport(
        <div style={{ width: '160px' }}>
          <Select defaultValue="long">
            <SelectTrigger aria-label="string class select">
              <SelectValue data-testid="value-string" className="text-end" />
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="long">
                <SelectItemText>A very long option label that should truncate</SelectItemText>
              </SelectItem>
            </SelectContent>
          </Select>
          <Select>
            <SelectTrigger aria-label="callback class select">
              <SelectValue
                data-testid="value-callback"
                placeholder="Choose an option"
                className={(state) => (state.placeholder ? 'opacity-50' : undefined)}
              />
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="a">
                <SelectItemText>Option A</SelectItemText>
              </SelectItem>
            </SelectContent>
          </Select>
        </div>,
      )

      const stringValueStyle = getComputedStyle(screen.getByTestId('value-string').element())
      expect(stringValueStyle.minWidth).toBe('0px')
      expect(stringValueStyle.flexGrow).toBe('1')
      expect(stringValueStyle.overflow).toBe('hidden')
      expect(stringValueStyle.textOverflow).toBe('ellipsis')
      expect(stringValueStyle.whiteSpace).toBe('nowrap')
      expect(stringValueStyle.textAlign).toBe('end')

      const callbackValueStyle = getComputedStyle(screen.getByTestId('value-callback').element())
      expect(callbackValueStyle.textOverflow).toBe('ellipsis')
      expect(callbackValueStyle.opacity).toBe('0.5')
    })
  })

  describe('SelectContent', () => {
    it('should keep long options inside a narrow viewport', async () => {
      const popupRef = React.createRef<HTMLDivElement>()
      const originalViewport = {
        height: window.innerHeight,
        width: window.innerWidth,
      }

      await page.viewport(320, 568)

      try {
        const screen = await render(
          <div style={{ width: '100vw' }}>
            <Select open defaultValue="english">
              <SelectTrigger aria-label="deployment target">
                <SelectValue />
                <SelectIcon />
              </SelectTrigger>
              <SelectContent ref={popupRef}>
                <SelectItem value="english">
                  <SelectItemText>
                    Production deployment with a long provider and region identifier
                  </SelectItemText>
                </SelectItem>
                <SelectItem value="chinese">
                  <SelectItemText>生产环境中的超长模型服务供应商和区域标识名称</SelectItemText>
                </SelectItem>
              </SelectContent>
            </Select>
          </div>,
        )

        await expect.element(screen.getByRole('listbox')).toBeVisible()
        await vi.waitFor(() => {
          const viewportWidth = document.documentElement.clientWidth
          const popupBounds = popupRef.current?.getBoundingClientRect()

          expect(popupBounds).toBeDefined()
          expect(viewportWidth).toBe(320)
          expect(popupBounds?.left).toBeGreaterThanOrEqual(0)
          expect(popupBounds?.right).toBeLessThanOrEqual(viewportWidth)
          expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(viewportWidth)
        })
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should keep a long list inside a short viewport and let it scroll', async () => {
      const popupRef = React.createRef<HTMLDivElement>()
      const longOptions = Array.from({ length: 30 }, (_, index) => `option-${index + 1}`)
      const originalViewport = {
        height: window.innerHeight,
        width: window.innerWidth,
      }

      await page.viewport(800, 360)

      try {
        const screen = await render(
          <div style={{ padding: 16 }}>
            <Select open defaultValue="option-1">
              <SelectTrigger aria-label="deployment target">
                <SelectValue />
                <SelectIcon />
              </SelectTrigger>
              <SelectContent ref={popupRef}>
                {longOptions.map((option) => (
                  <SelectItem key={option} value={option}>
                    <SelectItemText>{option}</SelectItemText>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>,
        )

        const list = screen.getByRole('listbox')
        await expect.element(list).toBeVisible()
        await vi.waitFor(() => {
          const popupBounds = popupRef.current!.getBoundingClientRect()

          expect(window.innerHeight).toBe(360)
          expect(popupBounds.top).toBeGreaterThanOrEqual(0)
          expect(popupBounds.bottom).toBeLessThanOrEqual(window.innerHeight)
          expect(list.element().scrollHeight).toBeGreaterThan(list.element().clientHeight)
        })
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should preserve an explicit popup width when the viewport has enough space', async () => {
      const popupRef = React.createRef<HTMLDivElement>()
      const originalViewport = {
        height: window.innerHeight,
        width: window.innerWidth,
      }

      await page.viewport(800, 600)

      try {
        const screen = await render(
          <div style={{ width: '256px' }}>
            <Select open defaultValue="stable">
              <SelectTrigger aria-label="package version">
                <SelectValue />
                <SelectIcon />
              </SelectTrigger>
              <SelectContent ref={popupRef} className="w-lg">
                <SelectItem value="stable">
                  <SelectItemText>Stable package version</SelectItemText>
                </SelectItem>
              </SelectContent>
            </Select>
          </div>,
        )

        await expect.element(screen.getByRole('listbox')).toBeVisible()
        await vi.waitFor(() => {
          expect(popupRef.current?.getBoundingClientRect().width).toBe(512)
        })
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should render a group label without replacing the trigger name', async () => {
      const screen = await renderWithSafeViewport(
        <Select open defaultValue="seattle">
          <SelectTrigger aria-label="city select">
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectGroupLabel>Popular cities</SelectGroupLabel>
              <SelectItem value="seattle">
                <SelectItemText>Seattle</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            </SelectGroup>
          </SelectContent>
        </Select>,
      )

      await expect
        .element(screen.getByRole('combobox', { name: 'city select' }))
        .toBeInTheDocument()
      await expect.element(screen.getByText('Popular cities')).toBeInTheDocument()
    })

    it('should use positioning attributes when side and align are not provided', async () => {
      const screen = await renderOpenSelect()

      await vi.waitFor(() => {
        const positioner = screen.getByRole('listbox').element().closest('[data-side]')
        expect(positioner).toHaveAttribute('data-side', 'bottom')
        expect(positioner).toHaveAttribute('data-align', 'start')
      })
    })

    it('should preserve positioning attributes when positioning props are provided', async () => {
      const screen = await renderOpenSelect({
        contentProps: {
          side: 'top',
          align: 'end',
          sideOffset: 12,
          alignOffset: 6,
        },
      })

      await vi.waitFor(() => {
        const positioner = screen.getByRole('listbox').element().closest('[data-side]')
        expect(positioner).toHaveAttribute('data-side', 'top')
        expect(positioner).toHaveAttribute('data-align', 'end')
      })
    })

    it('should forward popup props directly', async () => {
      const onPopupClick = vi.fn()
      const popupRef = React.createRef<HTMLDivElement>()

      const screen = await render(
        <Select open defaultValue="seattle">
          <SelectTrigger aria-label="city select">
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent id="select-popup" ref={popupRef} onClick={onPopupClick}>
            <SelectItem value="seattle">
              <SelectItemText>Seattle</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      await screen.getByRole('listbox').click()

      expect(popupRef.current).toHaveAttribute('id', 'select-popup')
      await expect.element(screen.getByRole('listbox')).toBeVisible()
      expect(onPopupClick).toHaveBeenCalledTimes(1)
    })

    it('should preserve selection behavior when composed through explicit anatomy', async () => {
      const onValueChange = vi.fn()
      const screen = await renderWithSafeViewport(
        <Select open defaultValue="seattle" onValueChange={onValueChange}>
          <SelectTrigger aria-label="city select">
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectPortal>
            <SelectPositioner>
              <SelectPopup>
                <SelectList>
                  <SelectItem value="seattle">
                    <SelectItemText>Seattle</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                  <SelectItem value="new-york">
                    <SelectItemText>New York</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                </SelectList>
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </Select>,
      )

      await screen.getByRole('option', { name: 'New York' }).click()

      expect(onValueChange.mock.calls[0]?.[0]).toBe('new-york')
    })
  })

  describe('SelectItem', () => {
    it('should expose disabled item semantics', async () => {
      const screen = await render(
        <Select open defaultValue="seattle">
          <SelectTrigger aria-label="city select">
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="seattle">
              <SelectItemText>Seattle</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
            <SelectItem value="new-york" disabled aria-label="Disabled New York">
              <SelectItemText>New York</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      await expect
        .element(screen.getByRole('option', { name: 'Disabled New York' }))
        .toHaveAttribute('aria-disabled', 'true')
    })

    it('should support custom composition with SelectItemText without indicator', async () => {
      const screen = await render(
        <Select open defaultValue="a">
          <SelectTrigger aria-label="custom select">
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="a" className="gap-2">
              <SelectItemText>Custom Item</SelectItemText>
            </SelectItem>
          </SelectContent>
        </Select>,
      )

      await expect.element(screen.getByRole('option', { name: 'Custom Item' })).toBeInTheDocument()
    })
  })

  describe('Interactive flows', () => {
    it('opens via ArrowDown, moves focus through options, and selects on Enter', async () => {
      const cityItems = [
        { label: 'Seattle', value: 'seattle' },
        { label: 'New York', value: 'new-york' },
        { label: 'Tokyo', value: 'tokyo' },
        { label: 'Paris', value: 'paris' },
      ]
      const screen = await render(
        <Select items={cityItems} defaultValue="seattle">
          <SelectTrigger aria-label="City">
            <SelectValue placeholder="Select a city" />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {cityItems.map((city) => (
              <SelectItem key={city.value} value={city.value}>
                <SelectItemText>{city.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>,
      )

      const trigger = screen.getByRole('combobox', { name: 'City' })
      await expect.element(trigger).toHaveTextContent('Seattle')

      ;(trigger.element() as HTMLElement).focus()
      await userEvent.keyboard('{ArrowDown}')
      await expect.element(screen.getByRole('option', { name: 'Tokyo' })).toBeVisible()
      await expect.element(screen.getByRole('option', { name: 'Seattle' })).toHaveFocus()

      await userEvent.keyboard('{ArrowDown}')
      await expect.element(screen.getByRole('option', { name: 'New York' })).toHaveFocus()
      await userEvent.keyboard('{ArrowDown}')
      await expect.element(screen.getByRole('option', { name: 'Tokyo' })).toHaveFocus()
      await userEvent.keyboard('{Enter}')

      await expect.element(trigger).toHaveTextContent('Tokyo')
      await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
    })

    it('validates a required select inside Form and clears invalid state once a value is chosen', async () => {
      const timezoneItems = [
        { label: 'UTC', value: 'utc' },
        { label: 'Pacific (PST)', value: 'pst' },
      ]
      const screen = await render(
        <Form aria-label="Timezone form" onFormSubmit={() => undefined}>
          <Field name="timezone">
            <Select items={timezoneItems} required>
              <SelectLabel>Timezone</SelectLabel>
              <SelectTrigger>
                <SelectValue placeholder="Choose a timezone" />
                <SelectIcon />
              </SelectTrigger>
              <SelectContent>
                {timezoneItems.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    <SelectItemText>{item.label}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FieldError match="valueMissing">Timezone is required.</FieldError>
          </Field>
          <Button type="submit" variant="primary">
            Save
          </Button>
        </Form>,
      )

      const trigger = screen.getByRole('combobox', { name: 'Timezone' })
      await expect.element(trigger).not.toHaveAttribute('data-invalid')
      await expect.element(trigger).not.toHaveAttribute('data-valid')
      await screen.getByRole('button', { name: 'Save' }).click()

      await expect.element(screen.getByText('Timezone is required.')).toBeVisible()
      await expect.element(trigger).toHaveAttribute('data-invalid')
      await expect.element(trigger).toHaveAttribute('aria-invalid', 'true')

      ;(trigger.element() as HTMLElement).focus()
      await userEvent.keyboard('{ArrowDown}')
      await screen.getByRole('option', { name: 'UTC' }).click()

      await expect.element(trigger).toHaveTextContent('UTC')
      await expect.element(trigger).not.toHaveAttribute('data-invalid')
      await expect.element(trigger).toHaveAttribute('data-valid')
      await expect.element(screen.getByText('Timezone is required.')).not.toBeInTheDocument()
    })
  })

  describe('SelectList padding', () => {
    it('should keep its padding around custom content in a select that does not filter', async () => {
      const screen = await renderWithSafeViewport(
        <Select defaultOpen>
          <SelectTrigger aria-label="Credential">
            <SelectValue placeholder="Choose a credential" />
          </SelectTrigger>
          <SelectContent>
            <div>No credentials yet</div>
          </SelectContent>
        </Select>,
      )

      await expect.element(screen.getByText('No credentials yet')).toBeVisible()
      expect(getComputedStyle(screen.getByRole('listbox').element()).paddingTop).toBe('4px')
    })
  })

  describe('filtering', () => {
    const regionGroups = [
      { label: 'Americas', regions: ['US East', 'US West', 'Brazil'] },
      { label: 'Europe', regions: ['Frankfurt', 'Ireland'] },
    ]

    function FilterableSelect({
      groups = regionGroups,
    }: {
      groups?: { label: string; regions: string[] }[]
    }) {
      return (
        <SelectFilterProvider>
          <Select defaultOpen>
            <SelectTrigger aria-label="Region">
              <SelectValue placeholder="Choose a region" />
              <SelectIcon />
            </SelectTrigger>
            <SelectPortal>
              <SelectPositioner>
                <SelectPopup>
                  <SelectInputGroup>
                    <SelectInput aria-label="Filter regions" />
                    <SelectClear data-testid="clear" />
                  </SelectInputGroup>
                  <SelectEmpty>No regions match</SelectEmpty>
                  <SelectList>
                    {groups.map((group, index) => (
                      <SelectGroup key={group.label}>
                        {index > 0 && <SelectSeparator data-testid={`separator-${group.label}`} />}
                        <SelectGroupLabel>{group.label}</SelectGroupLabel>
                        {group.regions.map((region) => (
                          <SelectItem key={region} value={region}>
                            <SelectItemText>{region}</SelectItemText>
                            <SelectItemIndicator />
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    ))}
                  </SelectList>
                </SelectPopup>
              </SelectPositioner>
            </SelectPortal>
          </Select>
        </SelectFilterProvider>
      )
    }

    it('should keep the input in view while only the list scrolls in a short viewport', async () => {
      const originalViewport = { height: window.innerHeight, width: window.innerWidth }
      await page.viewport(800, 260)

      try {
        const screen = await render(
          <FilterableSelect
            groups={[
              {
                label: 'Regions',
                regions: Array.from({ length: 30 }, (_, index) => `Region ${index + 1}`),
              },
            ]}
          />,
        )
        const popup = screen.getByRole('dialog')
        const list = screen.getByRole('listbox')
        const input = screen.getByRole('searchbox', { name: 'Filter regions' })

        await expect.element(input).toHaveFocus()
        await userEvent.keyboard('{ArrowDown}'.repeat(30))
        await expect
          .element(screen.getByRole('option', { name: 'Region 30' }))
          .toHaveAttribute('data-highlighted')

        await expect
          .poll(() => popup.element().scrollHeight <= popup.element().clientHeight)
          .toBe(true)
        await expect
          .poll(() => list.element().scrollHeight > list.element().clientHeight)
          .toBe(true)
        await expect
          .poll(() => {
            const popupRect = popup.element().getBoundingClientRect()
            const inputRect = input.element().getBoundingClientRect()
            return inputRect.top >= popupRect.top && inputRect.bottom <= popupRect.bottom
          })
          .toBe(true)
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should hide the separator of the first remaining group', async () => {
      const screen = await renderWithSafeViewport(<FilterableSelect />)
      const separator = screen.getByTestId('separator-Europe')

      await expect.element(separator).toBeVisible()

      await userEvent.fill(screen.getByRole('searchbox', { name: 'Filter regions' }), 'fra')

      await expect.element(screen.getByRole('option', { name: 'Frankfurt' })).toBeVisible()
      await expect.element(screen.getByRole('option', { name: 'US East' })).not.toBeInTheDocument()
      await expect.element(separator).not.toBeVisible()
    })

    it('should clear the query from the clear control and keep focus in the input', async () => {
      const screen = await renderWithSafeViewport(<FilterableSelect />)
      const input = screen.getByRole('searchbox', { name: 'Filter regions' })

      await userEvent.fill(input, 'fra')
      await expect.element(screen.getByRole('option', { name: 'US East' })).not.toBeInTheDocument()

      await userEvent.click(screen.getByTestId('clear'))

      await expect.element(input).toHaveValue('')
      await expect.element(input).toHaveFocus()
      await expect.element(screen.getByRole('option', { name: 'US East' })).toBeVisible()
    })

    it('should hand the focus ring from the input to the list and select with Enter', async () => {
      const screen = await renderWithSafeViewport(<FilterableSelect />)
      const trigger = screen.getByRole('combobox', { name: 'Region' })
      const input = screen.getByRole('searchbox', { name: 'Filter regions' })
      const hasRing = () =>
        getComputedStyle(input.element().parentElement!).outlineStyle === 'solid'

      await expect.element(input).toHaveFocus()
      await expect.poll(hasRing).toBe(true)

      await userEvent.keyboard('ire{ArrowDown}')

      await expect
        .element(screen.getByRole('option', { name: 'Ireland' }))
        .toHaveAttribute('data-highlighted')
      await expect.element(input).toHaveFocus()
      await expect.poll(hasRing).toBe(false)

      await userEvent.keyboard('{Enter}')

      await expect.element(trigger).toHaveTextContent('Ireland')
      await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
    })

    it('should leave no list gap below the empty state when nothing matches', async () => {
      const screen = await renderWithSafeViewport(<FilterableSelect />)
      const list = screen.getByRole('listbox')

      await expect.poll(() => list.element().getBoundingClientRect().height).toBeGreaterThan(0)

      await userEvent.fill(screen.getByRole('searchbox', { name: 'Filter regions' }), 'mars')

      await expect.element(screen.getByText('No regions match')).toBeVisible()
      await expect.poll(() => list.element().getBoundingClientRect().height).toBe(0)
    })
  })

  describe('accessibility', () => {
    it('has no axe violations with the select popup open across light and dark themes', async () => {
      await expectA11yThemes({
        render: () => (
          <div className="w-64">
            <Select defaultValue="gpt-5">
              <SelectLabel>Model</SelectLabel>
              <SelectTrigger>
                <SelectValue placeholder="Choose a model" />
                <SelectIcon />
              </SelectTrigger>
              <SelectContent data-testid="select-a11y-popup">
                <SelectGroup>
                  <SelectGroupLabel>OpenAI</SelectGroupLabel>
                  <SelectItem value="gpt-5">
                    <SelectItemText>GPT-5</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                </SelectGroup>
                <SelectSeparator />
                <SelectGroup>
                  <SelectGroupLabel>Anthropic</SelectGroupLabel>
                  <SelectItem value="claude-opus">
                    <SelectItemText>Claude Opus</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                  <SelectItem value="enterprise" disabled>
                    <SelectItemText>Enterprise</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
        ),
        play: async ({ screen }) => {
          await screen.getByRole('combobox', { name: 'Model' }).click()
          const popup = screen.getByTestId('select-a11y-popup')
          await expect.element(popup).toBeVisible()
          await expect.poll(() => Number(getComputedStyle(popup.element()).opacity)).toBe(1)
        },
      })
    })

    it('has no axe violations in placeholder state across light and dark themes', async () => {
      await expectA11yThemes({
        rules: [
          {
            // `SelectValue` renders placeholder text in a DOM `<span>` with `components-input-text-placeholder` on `components-input-bg-normal` (2.31:1 light, 2.03:1 dark).
            id: 'color-contrast',
            selector: '*:not(span[data-placeholder])',
          },
        ],
        render: () => (
          <div className="w-64">
            <Select>
              <SelectLabel>Model</SelectLabel>
              <SelectTrigger>
                <SelectValue placeholder="Choose a model" />
                <SelectIcon />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="gpt-5">
                  <SelectItemText>GPT-5</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              </SelectContent>
            </Select>
          </div>
        ),
      })
    })

    it('has no axe violations for a filterable select across light and dark themes', async () => {
      await expectA11yThemes({
        render: () => (
          <div className="w-64">
            <SelectFilterProvider>
              <Select defaultValue="gpt-5">
                <SelectLabel>Model</SelectLabel>
                <SelectTrigger>
                  <SelectValue placeholder="Choose a model" />
                  <SelectIcon />
                </SelectTrigger>
                <SelectPortal>
                  <SelectPositioner>
                    <SelectPopup data-testid="select-filter-a11y-popup">
                      <SelectInputGroup>
                        <SelectInput aria-label="Filter models" placeholder="e.g. GPT-5" />
                        <SelectClear />
                      </SelectInputGroup>
                      <SelectEmpty>No models match</SelectEmpty>
                      <SelectList>
                        <SelectItem value="gpt-5">
                          <SelectItemText>GPT-5</SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                        <SelectItem value="claude-opus">
                          <SelectItemText>Claude Opus</SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                      </SelectList>
                    </SelectPopup>
                  </SelectPositioner>
                </SelectPortal>
              </Select>
            </SelectFilterProvider>
          </div>
        ),
        play: async ({ screen }) => {
          await screen.getByRole('combobox', { name: 'Model' }).click()
          const popup = screen.getByTestId('select-filter-a11y-popup')
          await expect.element(popup).toBeVisible()
          await expect.poll(() => Number(getComputedStyle(popup.element()).opacity)).toBe(1)
        },
      })
    })
  })
})
