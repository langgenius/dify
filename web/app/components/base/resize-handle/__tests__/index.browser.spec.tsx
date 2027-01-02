import type { ComponentProps } from 'react'
import { DirectionProvider } from '@langgenius/dify-ui/direction-provider'
import { createInstance } from 'i18next'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import { ResizeHandle } from '..'

vi.unmock('react-i18next')

const edgeOf = (element: Element, edge: 'left' | 'right' | 'top' | 'bottom') =>
  element.getBoundingClientRect()[edge]

function expectHandleOnEdge(edge: 'left' | 'right' | 'top' | 'bottom') {
  const panel = page.getByRole('region', { name: 'Resizable panel' }).element()
  const handle = page.getByRole('separator', { name: 'Panel size' }).element()
  const outward = edge === 'left' || edge === 'top' ? -1 : 1
  const opposite = ({ left: 'right', right: 'left', top: 'bottom', bottom: 'top' } as const)[edge]
  expect((edgeOf(handle, edge) - edgeOf(panel, edge)) * outward).toBe(4)
  expect((edgeOf(handle, opposite) - edgeOf(panel, edge)) * outward).toBe(-6)
}

function Panel({ side }: Pick<ComponentProps<typeof ResizeHandle>, 'side'>) {
  const [value, setValue] = useState(480)
  const horizontal = side === 'inline-start' || side === 'inline-end'
  return (
    <>
      <section
        id="panel"
        aria-label="Resizable panel"
        className="relative"
        style={horizontal ? { width: value, height: 100 } : { width: 100, height: value }}
      >
        <ResizeHandle
          side={side}
          value={value}
          min={400}
          max={600}
          aria-controls="panel"
          aria-label="Panel size"
          onValueChange={setValue}
        />
      </section>
      <button type="button">Next control</button>
    </>
  )
}

it.each([
  ['inline-start', 'ArrowLeft', 'ArrowRight', 'vertical', 'left'],
  ['inline-end', 'ArrowRight', 'ArrowLeft', 'vertical', 'right'],
  ['top', 'ArrowUp', 'ArrowDown', 'horizontal', 'top'],
  ['bottom', 'ArrowDown', 'ArrowUp', 'horizontal', 'bottom'],
] as const)(
  'resizes the panel from its %s edge using native keyboard input',
  async (side, increase, decrease, orientation, edge) => {
    const i18n = createInstance()
    await i18n.init({ lng: 'en-US', resources: { 'en-US': { common } }, keySeparator: false })
    await render(
      <I18nextProvider i18n={i18n}>
        <Panel side={side} />
      </I18nextProvider>,
    )
    expectHandleOnEdge(edge)
    await userEvent.tab()
    const handle = page.getByRole('separator', { name: 'Panel size' })
    const panel = page.getByRole('region', { name: 'Resizable panel' })
    const size = () =>
      panel.element().getBoundingClientRect()[orientation === 'vertical' ? 'width' : 'height']
    await expect.element(handle).toHaveFocus()
    await userEvent.keyboard(`{${increase}}`)
    await expect.element(handle).toHaveAttribute('aria-valuenow', '488')
    await userEvent.keyboard(`{Shift>}{${increase}}{/Shift}`)
    await expect
      .element(handle)
      .toHaveAttribute(
        'aria-valuetext',
        `${orientation === 'vertical' ? 'Width' : 'Height'}: 520 pixels`,
      )
    expect(size()).toBe(520)
    await userEvent.keyboard(`{${decrease}}`)
    await expect.element(handle).toHaveAttribute('aria-valuenow', '512')
    expect(size()).toBe(512)
    await userEvent.keyboard('{Home}')
    await expect.element(handle).toHaveAttribute('aria-valuenow', '400')
    await userEvent.keyboard(`{${decrease}}`)
    expect(size()).toBe(400)
    await userEvent.keyboard('{End}')
    await expect.element(handle).toHaveAttribute('aria-valuenow', '600')
    await userEvent.keyboard(`{${increase}}`)
    expect(size()).toBe(600)
    await userEvent.keyboard('{Control>}{ArrowRight}{/Control}{Alt>}{ArrowLeft}{/Alt}')
    expect(size()).toBe(600)
    await userEvent.tab()
    await expect.element(page.getByRole('button', { name: 'Next control' })).toHaveFocus()
  },
)

function DraggablePanel({
  initialValue = 100,
  max = 300,
  hideWhileDragging = false,
  onValueChange,
  onValueCommitted,
  onReset,
}: {
  initialValue?: number
  max?: number
  hideWhileDragging?: boolean
  onValueChange?: (value: number) => void
  onValueCommitted: (value: number) => void
  onReset?: () => void
}) {
  const [value, setValue] = useState(initialValue)
  const [handleShown, setHandleShown] = useState(true)
  return (
    <>
      <section
        id="panel"
        aria-label="Resizable panel"
        className="relative"
        style={{ height: value }}
      >
        {handleShown && (
          <ResizeHandle
            side="bottom"
            value={value}
            min={50}
            max={max}
            aria-controls="panel"
            aria-label="Panel size"
            onValueChange={(next) => {
              setValue(next)
              onValueChange?.(next)
              if (hideWhileDragging) setHandleShown(false)
            }}
            onValueCommitted={onValueCommitted}
            onReset={onReset}
          />
        )}
      </section>
      <button type="button">Drop here</button>
    </>
  )
}

const handle = () => page.getByRole('separator', { name: 'Panel size' })
const handleCenter = () => {
  const { left, top, width, height } = handle().element().getBoundingClientRect()
  return { x: left + width / 2, y: top + height / 2 }
}
const target = () => page.getByRole('button', { name: 'Drop here' })

it('changes the size throughout a drag and commits it once at the end', async () => {
  const onValueChange = vi.fn()
  const onValueCommitted = vi.fn()
  await render(<DraggablePanel onValueChange={onValueChange} onValueCommitted={onValueCommitted} />)
  await userEvent.dragAndDrop(handle(), target(), { steps: 5 })

  await expect.poll(() => onValueCommitted.mock.calls.length).toBe(1)
  expect(onValueChange.mock.calls.length).toBeGreaterThan(1)
  expect(onValueCommitted).toHaveBeenCalledWith(onValueChange.mock.lastCall![0])
  await expect
    .element(handle())
    .toHaveAttribute('aria-valuenow', String(onValueCommitted.mock.calls[0]![0]))
})

it('commits nothing when a drag cannot change the size', async () => {
  const onValueCommitted = vi.fn()
  await render(
    <DraggablePanel initialValue={299.6} max={299.6} onValueCommitted={onValueCommitted} />,
  )
  await userEvent.dragAndDrop(handle(), target(), { steps: 5 })

  await expect.element(handle()).toHaveAttribute('aria-valuenow', '299.6')
  expect(onValueCommitted).not.toHaveBeenCalled()
})

it('resets on a double click without committing a size', async () => {
  const onValueCommitted = vi.fn()
  const onReset = vi.fn()
  await render(<DraggablePanel onValueCommitted={onValueCommitted} onReset={onReset} />)
  await userEvent.dblClick(handle())

  expect(onReset).toHaveBeenCalledOnce()
  expect(onValueCommitted).not.toHaveBeenCalled()
})

it.each([
  { moved: 2, resets: 1 },
  { moved: 40, resets: 0 },
])('resets $resets times when the second press moves $moved pixels', async ({ moved, resets }) => {
  const onValueCommitted = vi.fn()
  const onReset = vi.fn()
  await render(<DraggablePanel onValueCommitted={onValueCommitted} onReset={onReset} />)
  const { x, y } = handleCenter()
  await userEvent.pointer([
    { keys: '[MouseLeft]', coords: { x, y } },
    { keys: '[MouseLeft>]', coords: { x, y } },
    { coords: { x, y: y + moved } },
    { keys: '[/MouseLeft]' },
  ])
  // Chrome sends this for the sequence above; simulated input does not.
  handle()
    .element()
    .dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: x, clientY: y + moved }))

  expect(onValueCommitted).toHaveBeenCalledExactlyOnceWith(100 + moved)
  expect(onReset).toHaveBeenCalledTimes(resets)
})

it('commits nothing when the pointer moves only along the edge', async () => {
  const onValueCommitted = vi.fn()
  await render(<DraggablePanel initialValue={250.4} onValueCommitted={onValueCommitted} />)
  const { x, y } = handleCenter()
  await userEvent.pointer([
    { keys: '[MouseLeft>]', coords: { x, y } },
    { coords: { x: x + 20, y } },
    { keys: '[/MouseLeft]' },
  ])

  await expect.element(handle()).toHaveAttribute('aria-valuenow', '250.4')
  expect(onValueCommitted).not.toHaveBeenCalled()
})

it('ends the drag when the handle is removed', async () => {
  const onValueCommitted = vi.fn()
  await render(<DraggablePanel hideWhileDragging onValueCommitted={onValueCommitted} />)
  await userEvent.dragAndDrop(handle(), target(), { steps: 5 })

  await expect.poll(() => onValueCommitted.mock.calls.length).toBe(1)
  await expect.element(handle()).not.toBeInTheDocument()
})

it.each([
  { side: 'inline-start', edge: 'right', grow: 40, increase: 'ArrowRight' },
  { side: 'inline-end', edge: 'left', grow: -40, increase: 'ArrowLeft' },
] as const)(
  'follows the pointer and arrow keys from the $side edge in a right-to-left page',
  async ({ side, edge, grow, increase }) => {
    await page.viewport(900, 600)
    await render(
      <DirectionProvider direction="rtl">
        <div dir="rtl" style={{ width: 700, paddingInline: 40 }}>
          <Panel side={side} />
        </div>
      </DirectionProvider>,
    )
    expectHandleOnEdge(edge)
    const { x, y } = handleCenter()
    await userEvent.pointer([
      { keys: '[MouseLeft>]', coords: { x, y } },
      { coords: { x: x + grow, y } },
      { keys: '[/MouseLeft]' },
    ])
    await expect.element(handle()).toHaveAttribute('aria-valuenow', '520')
    await userEvent.keyboard(`{${increase}}`)
    await expect.element(handle()).toHaveAttribute('aria-valuenow', '528')
  },
)
