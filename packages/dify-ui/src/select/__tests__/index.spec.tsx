import type {
  SelectChangeEventDetails,
  SelectContentProps,
  SelectProps,
  SelectTriggerProps,
} from '@langgenius/dify-ui/select'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Button } from '../../button'
import { Field, FieldError } from '../../field'
import { Fieldset } from '../../fieldset'
import { Form } from '../../form'
import { expectA11yThemes } from '../../internal/a11y-test'
import {
  Select,
  SelectClear,
  SelectContent,
  SelectGroup,
  SelectGroupLabel,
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
  SelectTriggerGroup,
  SelectValue,
} from '../index'

function SelectTypeExamples() {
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

void SelectTypeExamples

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

    it('updates a controlled multiple selection summary when toggling an option', async () => {
      const regions = [
        { label: 'US East', value: 'us-east' },
        { label: 'Europe West', value: 'eu-west' },
        { label: 'Asia Pacific', value: 'ap-southeast' },
      ] as const
      type Region = (typeof regions)[number]['value']

      function MultipleSelectExample() {
        const [value, setValue] = React.useState<Region[]>(['us-east', 'eu-west'])
        return (
          <Select<Region, true> items={regions} multiple value={value} onValueChange={setValue}>
            <SelectLabel>Deployment regions</SelectLabel>
            <SelectTrigger>
              <SelectValue<Region, true>>
                {(selectedRegions) => {
                  if (!selectedRegions?.length) return 'Choose regions'
                  const firstRegion = regions.find((item) => item.value === selectedRegions[0])
                  const extra = selectedRegions.length - 1
                  const label = firstRegion?.label ?? selectedRegions[0]
                  return extra > 0 ? `${label} (+${extra} more)` : label
                }}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {regions.map((item) => (
                <SelectItem<Region> key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      }

      const screen = await render(<MultipleSelectExample />)
      const trigger = screen.getByRole('combobox', { name: 'Deployment regions' })
      await expect.element(trigger).toHaveTextContent('US East (+1 more)')
      await trigger.click()

      const asiaOption = screen.getByRole('option', { name: 'Asia Pacific' })
      await asiaOption.click()

      await expect.element(trigger).toHaveTextContent('US East (+2 more)')
      await expect.element(asiaOption).toHaveAttribute('aria-selected', 'true')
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

  describe('SelectClear', () => {
    const cityItems = [
      { label: 'Seattle', value: 'seattle' },
      { label: 'New York', value: 'new-york' },
    ] as const

    const statusItems = [
      { label: 'All statuses', value: 'all' },
      { label: 'Succeeded', value: 'succeeded' },
      { label: 'Failed', value: 'failed' },
    ] as const

    it('clears a controlled single select to null, restores the dropdown icon, and refocuses the trigger', async () => {
      function ControlledClearableSelect() {
        const [value, setValue] = React.useState<string | null>('seattle')
        return (
          <Select items={cityItems} value={value} onValueChange={setValue}>
            <SelectLabel>City</SelectLabel>
            <SelectTriggerGroup>
              <SelectTrigger>
                <SelectValue placeholder="Choose a city" />
              </SelectTrigger>
              <SelectClear aria-label="Clear City" />
            </SelectTriggerGroup>
            <SelectContent>
              {cityItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      }

      const screen = await render(<ControlledClearableSelect />)
      const trigger = screen.getByRole('combobox', { name: 'City' })
      const clearButton = screen.getByRole('button', { name: 'Clear City' })

      await expect.element(trigger).toHaveTextContent('Seattle')
      await expect.element(clearButton).toBeVisible()
      const chevron = trigger.element().querySelector('.i-dify-ui-ri-arrow-down-s-line')!
      expect(chevron.checkVisibility()).toBe(false)

      await clearButton.click()

      await expect.element(trigger).toHaveTextContent('Choose a city')
      await expect.element(clearButton).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
      expect(chevron.checkVisibility()).toBe(true)
    })

    it('clears an uncontrolled select inside a form and respects canceled onValueChange events', async () => {
      let blockClear = true
      const onValueChange = vi.fn((_value: string | null, details: SelectChangeEventDetails) => {
        if (blockClear) details.cancel()
      })

      const screen = await render(
        <form aria-label="city form">
          <Select
            name="city"
            items={cityItems}
            defaultValue="seattle"
            onValueChange={onValueChange}
          >
            <SelectLabel>City</SelectLabel>
            <SelectTriggerGroup>
              <SelectTrigger>
                <SelectValue placeholder="Choose a city" />
              </SelectTrigger>
              <SelectClear aria-label="Clear City" />
            </SelectTriggerGroup>
            <SelectContent>
              {cityItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </form>,
      )

      const form = screen.getByRole('form', { name: 'city form' }).element() as HTMLFormElement
      const trigger = screen.getByRole('combobox', { name: 'City' })
      const clearButton = screen.getByRole('button', { name: 'Clear City' })

      expect(new FormData(form).get('city')).toBe('seattle')

      await clearButton.click()
      expect(onValueChange).toHaveBeenCalledTimes(1)
      expect(onValueChange.mock.calls[0]?.[0]).toBeNull()
      await expect.element(trigger).toHaveTextContent('Seattle')
      expect(new FormData(form).get('city')).toBe('seattle')

      blockClear = false
      await clearButton.click()
      expect(onValueChange).toHaveBeenCalledTimes(2)
      expect(onValueChange.mock.calls[1]?.[0]).toBeNull()
      await expect.element(trigger).toHaveTextContent('Choose a city')
      await expect.element(clearButton).not.toBeInTheDocument()
      expect(new FormData(form).get('city')).toBe('')
    })

    it('always clears a multiple select to an empty array even when clearedValue is passed', async () => {
      const onChangeSpy = vi.fn((next: string[]) => next.map((item) => item.toUpperCase()))

      function MultipleClearableSelect() {
        const [value, setValue] = React.useState<string[]>(['seattle', 'new-york'])
        return (
          <Select<string, true>
            multiple
            items={cityItems}
            value={value}
            onValueChange={(nextValue) => {
              onChangeSpy(nextValue)
              setValue(nextValue)
            }}
          >
            <SelectLabel>Cities</SelectLabel>
            <SelectTriggerGroup>
              <SelectTrigger>
                <SelectValue<string, true>>
                  {(selected) => (selected?.length ? selected.join(', ') : 'No cities')}
                </SelectValue>
              </SelectTrigger>
              <SelectClear clearedValue={null} aria-label="Clear Cities" />
            </SelectTriggerGroup>
            <SelectContent>
              {cityItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      }

      const screen = await render(<MultipleClearableSelect />)
      const trigger = screen.getByRole('combobox', { name: 'Cities' })
      const clearButton = screen.getByRole('button', { name: 'Clear Cities' })

      await expect.element(trigger).toHaveTextContent('seattle, new-york')
      await clearButton.click()
      expect(onChangeSpy).toHaveBeenCalledWith([])
      await expect.element(trigger).toHaveTextContent('No cities')
      await expect.element(clearButton).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('normalizes uncontrolled multiple defaultValue={null} to an empty array', async () => {
      const onValueChange = vi.fn()
      const screen = await render(
        <Select<string, true>
          multiple
          items={cityItems}
          defaultValue={null}
          onValueChange={onValueChange}
        >
          <SelectLabel>Uncontrolled cities</SelectLabel>
          <SelectTriggerGroup>
            <SelectTrigger>
              <SelectValue<string, true>>
                {(selected) =>
                  Array.isArray(selected) && selected.length > 0 ? selected.join(', ') : 'None'
                }
              </SelectValue>
            </SelectTrigger>
            <SelectClear aria-label="Clear Uncontrolled cities" />
          </SelectTriggerGroup>
          <SelectContent>
            {cityItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                <SelectItemText>{item.label}</SelectItemText>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>,
      )

      const trigger = screen.getByRole('combobox', { name: 'Uncontrolled cities' })
      const clearButton = screen.getByRole('button', { name: 'Clear Uncontrolled cities' })

      await expect.element(trigger).toHaveTextContent('None')
      await expect.element(clearButton).not.toBeInTheDocument()

      await trigger.click()
      await screen.getByRole('option', { name: 'Seattle' }).click()
      expect(onValueChange).toHaveBeenLastCalledWith(['seattle'], expect.any(Object))
      await expect.element(clearButton).toBeVisible()
    })

    it('preserves React 19 callback ref cleanup on SelectTrigger without re-binding on value changes', async () => {
      const cleanup = vi.fn()
      const triggerRefCallback = vi.fn(() => cleanup)

      const screen = await render(
        <Select items={cityItems} defaultValue="seattle">
          <SelectLabel>City ref</SelectLabel>
          <SelectTriggerGroup>
            <SelectTrigger ref={triggerRefCallback}>
              <SelectValue placeholder="Choose a city" />
            </SelectTrigger>
            <SelectClear aria-label="Clear City ref" />
          </SelectTriggerGroup>
          <SelectContent>
            {cityItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                <SelectItemText>{item.label}</SelectItemText>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>,
      )

      expect(triggerRefCallback).toHaveBeenCalledTimes(1)
      expect(cleanup).not.toHaveBeenCalled()

      await screen.getByRole('button', { name: 'Clear City ref' }).click()
      expect(triggerRefCallback).toHaveBeenCalledTimes(1)
      expect(cleanup).not.toHaveBeenCalled()

      await screen.unmount()
      expect(cleanup).toHaveBeenCalledTimes(1)
    })

    it('supports a non-null clearedValue baseline and keyboard clearing via Tab and Enter', async () => {
      function FilterClearableSelect() {
        const [status, setStatus] = React.useState<'all' | 'succeeded' | 'failed'>('all')
        return (
          <Select
            items={statusItems}
            value={status}
            onValueChange={(nextValue) => {
              if (nextValue) setStatus(nextValue)
            }}
          >
            <SelectLabel>Status</SelectLabel>
            <SelectTriggerGroup>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectClear clearedValue="all" aria-label="Clear Status" />
            </SelectTriggerGroup>
            <SelectContent>
              {statusItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      }

      const screen = await render(<FilterClearableSelect />)
      const trigger = screen.getByRole('combobox', { name: 'Status' })
      const clearButton = screen.getByRole('button', { name: 'Clear Status' })

      await expect.element(trigger).toHaveTextContent('All statuses')
      await expect.element(clearButton).not.toBeInTheDocument()

      await trigger.click()
      await screen.getByRole('option', { name: 'Failed' }).click()
      await expect.element(trigger).toHaveTextContent('Failed')
      await expect.element(clearButton).toBeVisible()

      ;(trigger.element() as HTMLElement).focus()
      await userEvent.keyboard('{Tab}')
      await expect.element(clearButton).toHaveFocus()
      await userEvent.keyboard('{Enter}')

      await expect.element(trigger).toHaveTextContent('All statuses')
      await expect.element(clearButton).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('disables SelectClear when Select or an enclosing Field is disabled and hides it when readOnly', async () => {
      const screen = await render(
        <div className="flex flex-col gap-3">
          <Field disabled>
            <Select items={cityItems} defaultValue="seattle">
              <SelectLabel>Field disabled</SelectLabel>
              <SelectTriggerGroup>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectClear aria-label="Clear Field disabled" />
              </SelectTriggerGroup>
              <SelectContent>
                {cityItems.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    <SelectItemText>{item.label}</SelectItemText>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>

          <Select items={cityItems} defaultValue="seattle" disabled>
            <SelectLabel>Select disabled</SelectLabel>
            <SelectTriggerGroup>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectClear aria-label="Clear Select disabled" />
            </SelectTriggerGroup>
            <SelectContent>
              {cityItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Fieldset disabled>
            <Field>
              <Select items={cityItems} defaultValue="seattle">
                <SelectLabel>Fieldset disabled</SelectLabel>
                <SelectTriggerGroup>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectClear aria-label="Clear Fieldset disabled" />
                </SelectTriggerGroup>
                <SelectContent>
                  {cityItems.map((item) => (
                    <SelectItem key={item.value} value={item.value}>
                      <SelectItemText>{item.label}</SelectItemText>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          </Fieldset>

          <Select items={cityItems} defaultValue="seattle" readOnly>
            <SelectLabel>Select readonly</SelectLabel>
            <SelectTriggerGroup>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectClear aria-label="Clear Select readonly" />
            </SelectTriggerGroup>
            <SelectContent>
              {cityItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>,
      )

      await expect
        .element(screen.getByRole('button', { name: 'Clear Field disabled' }))
        .toBeDisabled()
      await expect
        .element(screen.getByRole('button', { name: 'Clear Fieldset disabled' }))
        .toBeDisabled()
      await expect
        .element(screen.getByRole('button', { name: 'Clear Select disabled' }))
        .toBeDisabled()
      await expect
        .element(screen.getByRole('button', { name: 'Clear Select readonly' }))
        .not.toBeInTheDocument()
      const readonlyTrigger = screen.getByRole('combobox', { name: 'Select readonly' })
      expect(
        readonlyTrigger
          .element()
          .querySelector('.i-dify-ui-ri-arrow-down-s-line')!
          .checkVisibility(),
      ).toBe(true)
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
    it('has no axe violations with SelectClear visible across light and dark themes', async () => {
      await expectA11yThemes({
        render: () => (
          <div className="flex w-64 flex-col gap-3">
            {(['small', 'medium', 'large'] as const).map((size) => (
              <Select key={size} defaultValue="gpt-5">
                <SelectLabel>{`Model ${size}`}</SelectLabel>
                <SelectTriggerGroup size={size}>
                  <SelectTrigger>
                    <SelectValue placeholder="Choose a model" />
                  </SelectTrigger>
                  <SelectClear aria-label={`Clear Model ${size}`} />
                </SelectTriggerGroup>
                <SelectContent>
                  <SelectItem value="gpt-5">
                    <SelectItemText>GPT-5</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                </SelectContent>
              </Select>
            ))}
          </div>
        ),
      })
    })
  })
})
