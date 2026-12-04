import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Button } from '../../button'
import { useDirection } from '../../direction-provider'
import { Field, FieldDescription, FieldLabel } from '../../field'
import { expectA11yThemes } from '../../internal/a11y-test'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '../../popover'
import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxClear,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxLabel,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxStatus,
  ComboboxTrigger,
  ComboboxValue,
  createComboboxItems,
} from '../index'

type ResourceOption = {
  id: string
  label: string
}

const resourceOptions: ResourceOption[] = [
  { id: 'workflow', label: 'Workflow' },
  { id: 'dataset', label: 'Dataset' },
]
const resourceItems = createComboboxItems(resourceOptions, {
  getValue: (item) => item.id,
  getLabel: (item) => item.label,
})

function ComboboxTypeExamples() {
  return (
    <React.Fragment>
      <Combobox<string, true, ResourceOption>
        multiple
        items={resourceItems}
        value={['workflow']}
        filter={(item, query) => item.label.includes(query)}
        onValueChange={(value) => {
          const selectedIds: string[] = value
          void selectedIds
        }}
      >
        <ComboboxValue<string, true>>{(value) => value?.join(', ') ?? ''}</ComboboxValue>
        <ComboboxList<ResourceOption>>
          {(item) => <ComboboxItem<string> value={item.id}>{item.label}</ComboboxItem>}
        </ComboboxList>
        <ComboboxGroup<ResourceOption> items={resourceOptions}>
          <ComboboxCollection<ResourceOption>>
            {(item) => <ComboboxItem<string> value={item.id}>{item.label}</ComboboxItem>}
          </ComboboxCollection>
        </ComboboxGroup>
        {/* @ts-expect-error item anatomy accepts the derived string value, not the source object */}
        <ComboboxItem<string> value={resourceOptions[0]} />
      </Combobox>
      {/* @ts-expect-error root value uses the derived string domain, not the source object */}
      <Combobox<string, false, ResourceOption> items={resourceItems} value={resourceOptions[0]} />
    </React.Fragment>
  )
}

void ComboboxTypeExamples

const renderWithSafeViewport = (ui: React.ReactNode) =>
  render(<div style={{ minHeight: '100vh', minWidth: '100vw', padding: '240px' }}>{ui}</div>)

const asHTMLElement = (element: HTMLElement | SVGElement) => element as HTMLElement

const renderSelectLikeCombobox = ({
  children,
  open = false,
}: {
  children?: React.ReactNode
  open?: boolean
} = {}) =>
  renderWithSafeViewport(
    <Combobox open={open} defaultValue="workflow" items={['workflow', 'dataset']}>
      {children ?? (
        <React.Fragment>
          <ComboboxLabel data-testid="label">Resource type</ComboboxLabel>
          <ComboboxTrigger data-testid="trigger">
            <ComboboxValue placeholder="Select resource" />
          </ComboboxTrigger>
          <ComboboxPortal>
            <ComboboxPositioner data-testid="combobox-positioner">
              <ComboboxPopup aria-label="Choose a resource" data-testid="combobox-popup">
                <ComboboxInput aria-label="Filter resources" />
                <ComboboxStatus data-testid="status">2 options</ComboboxStatus>
                <ComboboxList data-testid="list">
                  <ComboboxItem value="workflow">
                    <ComboboxItemText>Workflow</ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                  <ComboboxItem value="dataset">
                    <ComboboxItemText>Dataset</ComboboxItemText>
                  </ComboboxItem>
                </ComboboxList>
                <ComboboxEmpty data-testid="empty">No options</ComboboxEmpty>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </React.Fragment>
      )}
    </Combobox>,
  )

const renderInputCombobox = ({
  children,
  open = false,
  readOnly = false,
}: {
  children?: React.ReactNode
  open?: boolean
  readOnly?: boolean
} = {}) =>
  renderWithSafeViewport(
    <Combobox
      open={open}
      readOnly={readOnly}
      defaultValue="workflow"
      items={['workflow', 'dataset']}
    >
      {children ?? (
        <React.Fragment>
          <ComboboxInputGroup data-testid="input-group">
            <ComboboxInput aria-label="Search resources" data-testid="input" />
            <ComboboxClear data-testid="clear" />
            <ComboboxInputTrigger data-testid="input-trigger" />
          </ComboboxInputGroup>
          <ComboboxPortal>
            <ComboboxPositioner>
              <ComboboxPopup data-testid="combobox-popup">
                <ComboboxList>
                  <ComboboxItem value="workflow">
                    <ComboboxItemText>Workflow</ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                </ComboboxList>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </React.Fragment>
      )}
    </Combobox>,
  )

describe('Combobox wrappers', () => {
  describe('Select-like trigger', () => {
    it('should render label and trigger with combobox semantics', async () => {
      const screen = await renderSelectLikeCombobox()

      await expect.element(screen.getByText('Resource type')).toBeInTheDocument()
      await expect
        .element(screen.getByRole('combobox', { name: 'Resource type' }))
        .toBeInTheDocument()
    })

    it('should expose readonly styling state while allowing options to be inspected', async () => {
      const screen = await render(
        <Combobox readOnly defaultValue="workflow" items={['workflow', 'dataset']}>
          <ComboboxTrigger aria-label="Resource type">
            <ComboboxValue />
          </ComboboxTrigger>
          <ComboboxPortal>
            <ComboboxPositioner>
              <ComboboxPopup aria-label="Resource type">
                <ComboboxList>
                  <ComboboxItem value="workflow">Workflow</ComboboxItem>
                  <ComboboxItem value="dataset">Dataset</ComboboxItem>
                </ComboboxList>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </Combobox>,
      )
      const trigger = screen.getByRole('combobox', { name: 'Resource type' })

      await expect.element(trigger).toHaveAttribute('data-readonly')
      await trigger.click()
      await expect.element(screen.getByRole('option', { name: 'Dataset' })).toBeVisible()
      await screen.getByRole('option', { name: 'Dataset' }).click()
      await expect.element(trigger).toHaveTextContent('workflow')
    })
  })

  describe('Input group and controls', () => {
    it('should keep the popup trigger and hide clear when read-only', async () => {
      const screen = await renderInputCombobox({ readOnly: true })

      await expect.element(screen.getByTestId('input-trigger')).toBeVisible()
      await expect.element(screen.getByTestId('clear')).not.toBeVisible()
    })

    it('should show the compound focus surface when keyboard users enter without Field', async () => {
      const screen = await renderInputCombobox()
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
      const screen = await renderInputCombobox({
        children: (
          <ComboboxInputGroup>
            <ComboboxInput
              aria-label="Search resources"

              placeholder="Find a resource"
              required
            />
          </ComboboxInputGroup>
        ),
      })

      await expect
        .element(screen.getByRole('combobox', { name: 'Search resources' }))
        .toHaveAttribute('autocomplete', 'off')
      await expect
        .element(screen.getByRole('combobox', { name: 'Search resources' }))
        .toHaveAttribute('placeholder', 'Find a resource')
      await expect
        .element(screen.getByRole('combobox', { name: 'Search resources' }))
        .toBeRequired()
    })

    it('should not inject input-only attributes into a custom textarea', async () => {
      const screen = await renderInputCombobox({
        children: (
          <ComboboxInputGroup>
            <ComboboxInput aria-label="Search resources" render={<textarea />} />
          </ComboboxInputGroup>
        ),
      })

      await expect.element(screen.getByLabelText('Search resources')).not.toHaveAttribute('type')
    })

    it('should provide fallback aria labels and decorative icons for input controls', async () => {
      const screen = await renderInputCombobox()

      await expect
        .element(screen.getByRole('button', { name: 'Clear combobox' }))
        .toHaveAttribute('type', 'button')
      await expect
        .element(screen.getByRole('button', { name: 'Open combobox options' }))
        .toHaveAttribute('type', 'button')
    })

    it('should rely on aria-labelledby when provided instead of injecting fallback labels', async () => {
      const screen = await renderInputCombobox({
        children: (
          <React.Fragment>
            <span id="clear-label">Clear from label</span>
            <span id="trigger-label">Trigger from label</span>
            <ComboboxInputGroup>
              <ComboboxInput aria-label="Search resources" />
              <ComboboxClear aria-labelledby="clear-label" />
              <ComboboxInputTrigger aria-labelledby="trigger-label" />
            </ComboboxInputGroup>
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
  })

  describe('Popup anatomy and options', () => {
    it('should keep the popup input visible and scroll the list in a short viewport', async () => {
      const popupRef = React.createRef<HTMLDivElement>()
      const longOptions = Array.from({ length: 30 }, (_, index) => `Resource ${index + 1}`)
      const originalViewport = {
        height: window.innerHeight,
        width: window.innerWidth,
      }

      await page.viewport(800, 360)

      try {
        const screen = await render(
          <div style={{ padding: 16 }}>
            <Combobox open items={longOptions}>
              <ComboboxTrigger aria-label="Resource">Choose resource</ComboboxTrigger>
              <ComboboxPortal>
                <ComboboxPositioner>
                  <ComboboxPopup ref={popupRef} aria-label="Choose a resource">
                    <ComboboxInput aria-label="Filter resources" />
                    <ComboboxList<string>>
                      {(item) => (
                        <ComboboxItem key={item} value={item}>
                          {item}
                        </ComboboxItem>
                      )}
                    </ComboboxList>
                  </ComboboxPopup>
                </ComboboxPositioner>
              </ComboboxPortal>
            </Combobox>
          </div>,
        )

        const input = screen.getByRole('combobox', { name: 'Filter resources' })
        const list = screen.getByRole('listbox')
        await expect.element(list).toBeVisible()
        await vi.waitFor(() => {
          const popupBounds = popupRef.current!.getBoundingClientRect()
          const inputBounds = input.element().getBoundingClientRect()

          expect(window.innerHeight).toBe(360)
          expect(popupBounds.top).toBeGreaterThanOrEqual(0)
          expect(popupBounds.bottom).toBeLessThanOrEqual(window.innerHeight)
          expect(inputBounds.top).toBeGreaterThanOrEqual(popupBounds.top)
          expect(inputBounds.bottom).toBeLessThanOrEqual(popupBounds.bottom)
          expect(list.element().scrollHeight).toBeGreaterThan(list.element().clientHeight)
          expect(popupRef.current!.scrollHeight).toBeLessThanOrEqual(popupRef.current!.clientHeight)
        })
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should render source objects while exposing primitive selected values', async () => {
      const onValueChange = vi.fn<(value: string | null) => void>()
      const screen = await render(
        <Combobox<string, false, ResourceOption>
          defaultOpen
          items={resourceItems}
          defaultValue="workflow"
          filter={(item, query) => item.label.toLowerCase().includes(query.toLowerCase())}
          onValueChange={(nextValue) => onValueChange(nextValue)}
        >
          <ComboboxInput aria-label="Filter resources" />
          <ComboboxList<ResourceOption>>
            {(item) => (
              <ComboboxItem<string> key={item.id} value={item.id}>
                {item.label}
              </ComboboxItem>
            )}
          </ComboboxList>
        </Combobox>,
      )

      await expect
        .element(screen.getByRole('option', { name: 'Workflow' }))
        .toHaveAttribute('aria-selected', 'true')
      await userEvent.click(screen.getByRole('option', { name: 'Dataset' }))

      expect(onValueChange).toHaveBeenCalledWith('dataset')
    })

    it('should use default overlay placement', async () => {
      const screen = await renderSelectLikeCombobox({ open: true })

      await expect
        .element(screen.getByTestId('combobox-positioner'))
        .toHaveAttribute('data-side', 'bottom')
      await expect
        .element(screen.getByTestId('combobox-positioner'))
        .toHaveAttribute('data-align', 'start')
      await expect
        .element(screen.getByRole('dialog', { name: 'Choose a resource' }))
        .toBeInTheDocument()
    })

    it('should apply custom placement side and passthrough popup props', async () => {
      const onPopupClick = vi.fn()
      const screen = await renderWithSafeViewport(
        <Combobox open defaultValue="workflow" items={['workflow']}>
          <ComboboxTrigger aria-label="Resource type">
            <ComboboxValue />
          </ComboboxTrigger>
          <ComboboxPortal>
            <ComboboxPositioner
              side="top"
              align="end"
              sideOffset={12}
              alignOffset={6}
              data-testid="combobox-positioner"
            >
              <ComboboxPopup
                aria-label="Choose a resource"
                data-testid="combobox-popup"
                onClick={onPopupClick}
              >
                <ComboboxInput aria-label="Filter resources" />
                <ComboboxList>
                  <ComboboxItem value="workflow">
                    <ComboboxItemText>Workflow</ComboboxItemText>
                  </ComboboxItem>
                </ComboboxList>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </Combobox>,
      )

      await screen.getByTestId('combobox-popup').click()

      await expect
        .element(screen.getByTestId('combobox-positioner'))
        .toHaveAttribute('data-side', 'top')
      expect(onPopupClick).toHaveBeenCalledTimes(1)
    })

    it('names the dialog popup when the input is composed inside it', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox open items={['workflow']}>
          <ComboboxLabel>Resource type</ComboboxLabel>
          <ComboboxTrigger>Choose resource</ComboboxTrigger>
          <ComboboxPortal>
            <ComboboxPositioner>
              <ComboboxPopup aria-label="Choose a resource">
                <ComboboxInput aria-label="Filter resources" />
                <ComboboxList>
                  <ComboboxItem value="workflow">Workflow</ComboboxItem>
                </ComboboxList>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </Combobox>,
      )

      await expect
        .element(screen.getByRole('dialog', { name: 'Choose a resource' }))
        .toBeInTheDocument()
      await expect
        .element(screen.getByRole('combobox', { name: 'Filter resources' }))
        .toBeInTheDocument()
    })

    it('keeps an empty live region mounted without visible spacing', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox items={[]}>
          <ComboboxInput aria-label="Search resources" />
          <ComboboxStatus>{null}</ComboboxStatus>
        </Combobox>,
      )

      const status = screen.getByRole('status')

      expect(status.element().getBoundingClientRect().height).toBe(0)
    })

    it('should navigate function-rendered items with arrow keys', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox defaultValue="workflow" items={['workflow', 'dataset', 'app']}>
          <ComboboxInputGroup>
            <ComboboxInput aria-label="Search resources" />
          </ComboboxInputGroup>
          <ComboboxPortal>
            <ComboboxPositioner>
              <ComboboxPopup>
                <ComboboxList<string>>
                  {(item) => (
                    <ComboboxItem key={item} value={item}>
                      <ComboboxItemText>{item}</ComboboxItemText>
                      <ComboboxItemIndicator />
                    </ComboboxItem>
                  )}
                </ComboboxList>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </Combobox>,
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

  describe('Multiple selection chips', () => {
    it('should show the compound focus surface for a nested input without Field', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox multiple items={['maya', 'nora']}>
          <ComboboxInputGroup data-testid="input-group">
            <ComboboxChips>
              <ComboboxInput aria-label="Reviewers" data-testid="input" />
            </ComboboxChips>
          </ComboboxInputGroup>
        </Combobox>,
      )
      const inputGroup = screen.getByTestId('input-group')
      const input = screen.getByTestId('input')
      const restingOutlineStyle = getComputedStyle(inputGroup.element()).outlineStyle

      await userEvent.keyboard('{Tab}')

      await expect.element(input).toHaveFocus()
      await expect
        .poll(() => getComputedStyle(inputGroup.element()).outlineStyle)
        .not.toBe(restingOutlineStyle)
    })

    it('should transfer the focus ring from the input group to a chip on ArrowLeft', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox multiple defaultValue={['maya', 'nora']} items={['maya', 'nora']}>
          <ComboboxInputGroup data-testid="input-group">
            <ComboboxValue<string, true>>
              {(selectedValue) => (
                <ComboboxChips>
                  {selectedValue?.map((item) => (
                    <ComboboxChip key={item} data-testid={`chip-${item}`}>
                      <span>{item}</span>
                      <ComboboxChipRemove aria-label={`Remove ${item}`} />
                    </ComboboxChip>
                  ))}
                  <ComboboxInput aria-label="Reviewers" data-testid="input" />
                </ComboboxChips>
              )}
            </ComboboxValue>
          </ComboboxInputGroup>
        </Combobox>,
      )
      const inputGroup = screen.getByTestId('input-group')
      const input = screen.getByTestId('input')
      const chip = screen.getByTestId('chip-nora')
      const restingGroupOutlineStyle = getComputedStyle(inputGroup.element()).outlineStyle

      await userEvent.keyboard('{Tab}')
      await expect.element(input).toHaveFocus()
      await expect.poll(() => getComputedStyle(inputGroup.element()).outlineStyle).toBe('solid')

      await userEvent.keyboard('{ArrowLeft}')
      await expect.element(chip).toHaveFocus()
      await expect
        .poll(() => getComputedStyle(inputGroup.element()).outlineStyle)
        .toBe(restingGroupOutlineStyle)
      await expect.poll(() => getComputedStyle(chip.element()).outlineStyle).toBe('solid')
      await expect.poll(() => getComputedStyle(chip.element()).outlineOffset).toBe('-2px')
    })

    it('should expose a controlled null value to a typed multiple value renderer', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox<string, true> multiple value={null}>
          <ComboboxInputGroup>
            <ComboboxValue<string, true>>
              {(selectedValue) =>
                selectedValue === null ? 'No reviewers selected' : selectedValue.join(', ')
              }
            </ComboboxValue>
            <ComboboxInput aria-label="Reviewers" />
          </ComboboxInputGroup>
        </Combobox>,
      )

      await expect.element(screen.getByText('No reviewers selected')).toBeInTheDocument()
    })

    it('should give chip remove buttons a default accessible name and non-submit type', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox multiple defaultValue={['maya']} items={['maya', 'nora']}>
          <ComboboxInputGroup>
            <ComboboxChips data-testid="chips">
              <ComboboxValue<string, true>>
                {(selectedValue) => (
                  <React.Fragment>
                    {selectedValue?.map((item) => (
                      <ComboboxChip key={item}>
                        <span>{item}</span>
                        <ComboboxChipRemove data-testid="remove-chip" />
                      </ComboboxChip>
                    ))}
                    <ComboboxInput aria-label="Reviewers" />
                  </React.Fragment>
                )}
              </ComboboxValue>
            </ComboboxChips>
          </ComboboxInputGroup>
        </Combobox>,
      )

      await expect
        .element(screen.getByRole('button', { name: 'Remove selected item' }))
        .toHaveAttribute('type', 'button')
    })

    it('should preserve chip remove aria-labelledby over fallback label', async () => {
      const screen = await renderWithSafeViewport(
        <Combobox multiple defaultValue={['maya']} items={['maya']}>
          <ComboboxInputGroup>
            <ComboboxChips>
              <ComboboxValue<string, true>>
                {(selectedValue) => (
                  <React.Fragment>
                    {selectedValue?.map((item) => (
                      <ComboboxChip key={item}>
                        <span id="remove-maya">Remove Maya</span>
                        <ComboboxChipRemove aria-labelledby="remove-maya" />
                      </ComboboxChip>
                    ))}
                    <ComboboxInput aria-label="Reviewers" />
                  </React.Fragment>
                )}
              </ComboboxValue>
            </ComboboxChips>
          </ComboboxInputGroup>
        </Combobox>,
      )

      await expect
        .element(screen.getByRole('button', { name: 'Remove Maya' }))
        .not.toHaveAttribute('aria-label')
    })
  })

  describe('Interactive flows', () => {
    type DemoOption = {
      value: string
      label: string
      meta?: string
    }

    const dataSourceOptions: DemoOption[] = [
      { value: 'knowledge-base', label: 'Knowledge Base', meta: 'Vector index' },
      { value: 'notion', label: 'Notion', meta: 'Synced pages' },
      { value: 'website', label: 'Website crawler', meta: 'Public URLs' },
      { value: 's3', label: 'S3 bucket', meta: 'Private files' },
    ]

    const reviewerOptions: DemoOption[] = [
      { value: 'maya', label: 'Maya Chen', meta: 'Product owner' },
      { value: 'liam', label: 'Liam Brooks', meta: 'Prompt engineer' },
      { value: 'nora', label: 'Nora Park', meta: 'Data steward' },
    ]

    const tagOptions: DemoOption[] = [
      { value: 'rag', label: 'RAG' },
      { value: 'production', label: 'Production' },
      { value: 'finance', label: 'Finance' },
    ]
    const tagItems = createComboboxItems(tagOptions, {
      getValue: (option) => option.value,
      getLabel: (option) => option.label,
    })

    const renderRichOption = (option: DemoOption) => (
      <ComboboxItem key={option.value} value={option}>
        <ComboboxItemText className="flex items-center gap-2">
          <span className="min-w-0 flex-1">
            <span className="block truncate system-sm-medium text-text-secondary">
              {option.label}
            </span>
            {option.meta && (
              <span className="block truncate system-xs-regular text-text-tertiary">
                {option.meta}
              </span>
            )}
          </span>
        </ComboboxItemText>
        <ComboboxItemIndicator />
      </ComboboxItem>
    )

    it('filters options by typing and commits a selection with ArrowDown and Enter', async () => {
      const screen = await render(
        <Field name="dataSource">
          <FieldLabel>Connect source</FieldLabel>
          <Combobox items={dataSourceOptions} defaultValue={dataSourceOptions[0]}>
            <ComboboxInputGroup>
              <ComboboxInput placeholder="Search data sources…" />
              <ComboboxClear />
              <ComboboxInputTrigger />
            </ComboboxInputGroup>
            <ComboboxPortal>
              <ComboboxPositioner>
                <ComboboxPopup>
                  <ComboboxList<DemoOption>>
                    {(option) => (
                      <ComboboxItem key={option.value} value={option}>
                        <ComboboxItemText>{option.label}</ComboboxItemText>
                        <ComboboxItemIndicator />
                      </ComboboxItem>
                    )}
                  </ComboboxList>
                </ComboboxPopup>
              </ComboboxPositioner>
            </ComboboxPortal>
          </Combobox>
        </Field>,
      )

      const input = screen.getByRole('combobox', { name: 'Connect source' })
      await expect.element(input).toHaveValue('Knowledge Base')
      await userEvent.clear(input)
      await userEvent.type(input, 'Notion')
      await expect.element(screen.getByRole('option', { name: 'Notion' })).toBeVisible()

      await userEvent.keyboard('{ArrowDown}{Enter}')
      await expect.element(input).toHaveValue('Notion')
      await expect.element(screen.getByRole('listbox')).not.toBeInTheDocument()
    })

    it('opens a select-like trigger popup with search input and updates the trigger on selection', async () => {
      const screen = await render(
        <Combobox items={dataSourceOptions} defaultValue={dataSourceOptions[1]}>
          <ComboboxLabel>Data source</ComboboxLabel>
          <ComboboxTrigger>
            <ComboboxValue placeholder="Choose source" />
            <ComboboxIcon />
          </ComboboxTrigger>
          <ComboboxPortal>
            <ComboboxPositioner>
              <ComboboxPopup aria-label="Data source">
                <ComboboxInputGroup>
                  <ComboboxInput aria-label="Search data sources" placeholder="Search sources…" />
                </ComboboxInputGroup>
                <ComboboxList<DemoOption>>{renderRichOption}</ComboboxList>
              </ComboboxPopup>
            </ComboboxPositioner>
          </ComboboxPortal>
        </Combobox>,
      )

      const trigger = screen.getByRole('combobox', { name: 'Data source' })
      await trigger.click()
      const popup = screen.getByRole('dialog', { name: 'Data source' })
      await expect.element(popup).toBeVisible()
      await userEvent.type(popup.getByRole('combobox', { name: 'Search data sources' }), 'Website')
      await popup.getByRole('option', { name: /Website crawler/ }).click()

      await expect.element(trigger).toHaveTextContent('Website crawler')
      await expect
        .element(screen.getByRole('dialog', { name: 'Data source' }))
        .not.toBeInTheDocument()
    })

    it('coordinates inline mode inside an external Popover and resets search input on reopen', async () => {
      function InlinePopoverExample() {
        const [open, setOpen] = React.useState(false)
        const [value, setValue] = React.useState<DemoOption | null>(null)
        const [inputValue, setInputValue] = React.useState('')

        return (
          <div>
            <Popover
              open={open}
              onOpenChange={setOpen}
              onOpenChangeComplete={(nextOpen) => {
                if (!nextOpen) setInputValue('')
              }}
            >
              <PopoverTrigger render={<Button variant="secondary" />}>
                Choose reviewer
              </PopoverTrigger>
              <PopoverContent side="bottom" align="start" sideOffset={4} className="w-80 p-0">
                <PopoverTitle className="sr-only">Choose reviewer</PopoverTitle>
                <Combobox
                  inline
                  open={open}
                  items={reviewerOptions}
                  value={value}
                  inputValue={inputValue}
                  itemToStringLabel={(option) => option.label}
                  onOpenChange={setOpen}
                  onValueChange={setValue}
                  onInputValueChange={setInputValue}
                >
                  <ComboboxInputGroup>
                    <ComboboxInput aria-label="Search reviewers" placeholder="Search reviewers…" />
                  </ComboboxInputGroup>
                  <ComboboxList<DemoOption>>{renderRichOption}</ComboboxList>
                  <ComboboxEmpty>No reviewers found</ComboboxEmpty>
                </Combobox>
              </PopoverContent>
            </Popover>
            <span>Selected reviewer: {value?.label ?? 'None'}</span>
          </div>
        )
      }

      const screen = await render(<InlinePopoverExample />)
      await screen.getByRole('button', { name: 'Choose reviewer' }).click()
      const popover = screen.getByRole('dialog', { name: 'Choose reviewer' })
      await expect.element(popover).toBeVisible()
      await userEvent.type(popover.getByRole('combobox', { name: 'Search reviewers' }), 'Nora')
      await popover.getByRole('option', { name: /Nora Park/ }).click()

      await expect.element(screen.getByText('Selected reviewer: Nora Park')).toBeVisible()
      await expect
        .element(screen.getByRole('dialog', { name: 'Choose reviewer' }))
        .not.toBeInTheDocument()

      await screen.getByRole('button', { name: 'Choose reviewer' }).click()
      const reopened = screen.getByRole('dialog', { name: 'Choose reviewer' })
      await expect.element(reopened).toBeVisible()
      await expect
        .element(reopened.getByRole('combobox', { name: 'Search reviewers' }))
        .toHaveValue('')
    })

    it('supports keyboard chip removal and updates accessible selection count in multiple mode', async () => {
      function MultipleChipsExample() {
        const [value, setValue] = React.useState<DemoOption[]>([
          reviewerOptions[0]!,
          reviewerOptions[1]!,
        ])
        const direction = useDirection()

        return (
          <Field name="reviewers">
            <FieldLabel>Reviewers</FieldLabel>
            <Combobox items={reviewerOptions} multiple value={value} onValueChange={setValue}>
              <ComboboxInputGroup>
                <ComboboxValue<DemoOption, true>>
                  {(selectedValue) => {
                    const selectedReviewers = selectedValue ?? []
                    return (
                      <ComboboxChips
                        aria-label={selectedReviewers.length > 0 ? 'Selected reviewers' : undefined}
                      >
                        {selectedReviewers.map((item) => (
                          <ComboboxChip
                            key={item.value}
                            aria-description="Press Backspace or Delete to remove"
                          >
                            <span>{item.label}</span>
                            <ComboboxChipRemove aria-label={`Remove ${item.label}`} />
                          </ComboboxChip>
                        ))}
                        <ComboboxInput
                          placeholder={selectedReviewers.length > 0 ? '' : 'Assign…'}
                        />
                      </ComboboxChips>
                    )
                  }}
                </ComboboxValue>
              </ComboboxInputGroup>
              <ComboboxPortal>
                <ComboboxPositioner>
                  <ComboboxPopup>
                    <ComboboxList<DemoOption>>{renderRichOption}</ComboboxList>
                  </ComboboxPopup>
                </ComboboxPositioner>
              </ComboboxPortal>
            </Combobox>
            <FieldDescription>
              Selected reviewers wrap inside the input.
              {value.length > 0 && (
                <span className="sr-only">
                  {` ${value.length} selected. From the start of the input, press ${direction === 'rtl' ? 'Right' : 'Left'} Arrow to focus the selected items`}
                </span>
              )}
            </FieldDescription>
          </Field>
        )
      }

      const screen = await render(<MultipleChipsExample />)
      await expect.element(screen.getByText('Maya Chen')).toBeVisible()
      await expect.element(screen.getByText('Liam Brooks')).toBeVisible()
      await expect
        .element(screen.getByRole('toolbar', { name: 'Selected reviewers' }))
        .toBeVisible()
      expect(screen.getByText('Liam Brooks').element().parentElement).toHaveAccessibleDescription(
        'Press Backspace or Delete to remove',
      )

      const input = screen.getByRole('combobox', { name: 'Reviewers' })
      await expect
        .element(input)
        .toHaveAccessibleDescription(
          'Selected reviewers wrap inside the input. 2 selected. From the start of the input, press Left Arrow to focus the selected items',
        )

      asHTMLElement(input.element()).focus()
      await userEvent.keyboard('{ArrowLeft}{Delete}')

      await expect.element(screen.getByText('Liam Brooks')).not.toBeInTheDocument()
      await expect.element(screen.getByText('Maya Chen')).toBeVisible()
      await expect
        .element(input)
        .toHaveAccessibleDescription(
          'Selected reviewers wrap inside the input. 1 selected. From the start of the input, press Left Arrow to focus the selected items',
        )
    })

    it('lets keyboard users highlight options in a read-only input combobox without changing the value', async () => {
      const screen = await render(
        <Field name="readOnlySource">
          <FieldLabel>Read-only source</FieldLabel>
          <Combobox items={dataSourceOptions} defaultValue={dataSourceOptions[2]} readOnly>
            <ComboboxInputGroup>
              <ComboboxInput placeholder="Read-only data source…" />
              <ComboboxInputTrigger />
            </ComboboxInputGroup>
            <ComboboxPortal>
              <ComboboxPositioner>
                <ComboboxPopup>
                  <ComboboxList<DemoOption>>{renderRichOption}</ComboboxList>
                </ComboboxPopup>
              </ComboboxPositioner>
            </ComboboxPortal>
          </Combobox>
        </Field>,
      )

      const input = screen.getByRole('combobox', { name: 'Read-only source' })
      await expect.element(input).toHaveValue('Website crawler')
      await input.click()
      await expect.element(screen.getByRole('option', { name: /Notion/ })).toBeVisible()
      await userEvent.keyboard('{ArrowDown}')
      await expect
        .element(screen.getByRole('option', { name: /S3 bucket/ }))
        .toHaveAttribute('data-highlighted')
      await userEvent.keyboard('{Enter}')
      await expect.element(input).toHaveValue('Website crawler')
    })

    it('synchronizes a controlled primitive ID value through createComboboxItems', async () => {
      function ControlledIdExample() {
        const [value, setValue] = React.useState<string | null>('production')
        return (
          <div>
            <Combobox<string, false, DemoOption>
              items={tagItems}
              value={value}
              onValueChange={setValue}
            >
              <ComboboxLabel>Default app tag</ComboboxLabel>
              <ComboboxTrigger render={<Button variant="secondary" />}>
                <ComboboxValue placeholder="Select tag" />
              </ComboboxTrigger>
              <ComboboxPortal>
                <ComboboxPositioner>
                  <ComboboxPopup aria-label="Default app tag">
                    <ComboboxInputGroup>
                      <ComboboxInput aria-label="Search app tags" placeholder="Search tags…" />
                    </ComboboxInputGroup>
                    <ComboboxList<DemoOption>>
                      {(option) => (
                        <ComboboxItem<string> key={option.value} value={option.value}>
                          <ComboboxItemText>{option.label}</ComboboxItemText>
                          <ComboboxItemIndicator />
                        </ComboboxItem>
                      )}
                    </ComboboxList>
                  </ComboboxPopup>
                </ComboboxPositioner>
              </ComboboxPortal>
            </Combobox>
            <span>Selected ID: {value ?? 'None'}</span>
          </div>
        )
      }

      const screen = await render(<ControlledIdExample />)
      const trigger = screen.getByRole('combobox', { name: 'Default app tag' })
      await expect.element(screen.getByText('Selected ID: production')).toBeVisible()
      await trigger.click()
      await screen.getByRole('option', { name: 'Finance' }).click()

      await expect.element(trigger).toHaveTextContent('Finance')
      await expect.element(screen.getByText('Selected ID: finance')).toBeVisible()
      await expect
        .element(screen.getByRole('dialog', { name: 'Default app tag' }))
        .not.toBeInTheDocument()
    })
  })

  describe('accessibility', () => {
    it('has no axe violations with the combobox popup open across light and dark themes', async () => {
      const a11yOptions = [
        { value: 'knowledge-base', label: 'Knowledge Base', meta: 'Vector index' },
        { value: 'notion', label: 'Notion', meta: 'Synced pages' },
      ]

      await expectA11yThemes({
        rules: [
          {
            // Dark-mode `text-text-tertiary` on `data-highlighted:bg-state-base-hover` resolves to 4.06:1.
            id: 'color-contrast',
            selector:
              '*:not(html[data-theme="dark"] [role="option"][data-highlighted] .text-text-tertiary)',
          },
        ],
        render: () => (
          <Field name="dataSource" className="w-80">
            <FieldLabel>Connect source</FieldLabel>
            <Combobox items={a11yOptions} defaultValue={a11yOptions[0]}>
              <ComboboxInputGroup>
                <ComboboxInput placeholder="Search data sources…" />
                <ComboboxClear />
                <ComboboxInputTrigger />
              </ComboboxInputGroup>
              <ComboboxPortal>
                <ComboboxPositioner>
                  <ComboboxPopup data-testid="combobox-a11y-popup">
                    <ComboboxList<{ value: string; label: string; meta: string }>>
                      {(option) => (
                        <ComboboxItem key={option.value} value={option}>
                          <ComboboxItemText className="flex flex-col">
                            <span>{option.label}</span>
                            <span className="system-xs-regular text-text-tertiary">
                              {option.meta}
                            </span>
                          </ComboboxItemText>
                          <ComboboxItemIndicator />
                        </ComboboxItem>
                      )}
                    </ComboboxList>
                  </ComboboxPopup>
                </ComboboxPositioner>
              </ComboboxPortal>
            </Combobox>
          </Field>
        ),
        play: async ({ screen }) => {
          await screen.getByRole('combobox', { name: 'Connect source' }).click()
          const popup = screen.getByTestId('combobox-a11y-popup')
          await expect.element(popup).toBeVisible()
          await expect.poll(() => Number(getComputedStyle(popup.element()).opacity)).toBe(1)
        },
      })
    })
  })
})
