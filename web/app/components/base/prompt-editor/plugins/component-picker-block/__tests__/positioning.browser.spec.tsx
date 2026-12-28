import type { NodeOutPutVar } from '@/app/components/workflow/types'
import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { ReactFlowProvider } from 'reactflow'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createTestQueryClient } from '@/test/query-client'
import PromptEditor from '../../../index'

const defaultVars: NodeOutPutVar[] = [
  {
    nodeId: 'start',
    title: 'Start',
    vars: [
      { variable: 'alpha', type: VarType.string },
      { variable: 'beta', type: VarType.number },
    ],
  },
]

function PositioningHarness({
  initialValue = '',
  containerStyle,
  editorClassName = 'min-h-24 p-2',
  onValueChange,
}: {
  initialValue?: string
  containerStyle?: React.CSSProperties
  editorClassName?: string
  onValueChange?: (value: string) => void
}) {
  const [queryClient] = useState(() => {
    const client = createTestQueryClient()
    seedModelProviderQueries(client)
    return client
  })
  const [value, setValue] = useState(initialValue)

  const handleChange = (next: string) => {
    setValue(next)
    onValueChange?.(next)
  }

  return (
    <QueryClientProvider client={queryClient}>
      <ReactFlowProvider>
        <EventEmitterContextProvider>
          <button type="button">Outside action</button>
          <div
            data-testid="clipping-host"
            style={{
              position: 'relative',
              width: 320,
              height: 140,
              overflow: 'hidden',
              border: '1px solid #ccc',
              ...containerStyle,
            }}
          >
            <PromptEditor
              aria-label="Prompt editor"
              className={editorClassName}
              value={value}
              onChange={handleChange}
              workflowVariableBlock={{
                show: true,
                variables: defaultVars,
                workflowNodesMap: { start: { title: 'Start', type: BlockEnum.Start } },
              }}
            />
          </div>
        </EventEmitterContextProvider>
      </ReactFlowProvider>
    </QueryClientProvider>
  )
}

const editor = () => page.getByRole('textbox', { name: 'Prompt editor' })
const pickerMenu = () => page.getByRole('listbox', { name: 'Typeahead menu', exact: true })

it('escapes overflow-hidden clipping, flips/shifts within the viewport, and aligns group header flush to top', async () => {
  await page.viewport(640, 480)
  await render(
    <PositioningHarness
      containerStyle={{ position: 'fixed', right: 12, bottom: 12, width: 200, height: 64 }}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/')
  const firstVar = pickerMenu().getByRole('option', { name: /alpha/ })
  await expect.element(firstVar).toBeVisible()

  const hostRect = page.getByTestId('clipping-host').element().getBoundingClientRect()
  const popupRect = firstVar.element().closest('[data-open]')!.getBoundingClientRect()
  const groupLabelRect = pickerMenu()
    .getByText('Start', { exact: true })
    .element()
    .getBoundingClientRect()

  // Portalled outside clipping container, flipped above bottom-edge caret, shifted inside right edge.
  expect(popupRect.top).toBeLessThan(hostRect.top)
  expect(popupRect.top).toBeGreaterThanOrEqual(0)
  expect(popupRect.bottom).toBeLessThanOrEqual(window.innerHeight)
  expect(popupRect.left).toBeGreaterThanOrEqual(8)
  expect(popupRect.right).toBeLessThanOrEqual(window.innerWidth - 8)

  // First group header sits flush inside the 4px popup padding (no extra 12px top margin gap).
  expect(groupLabelRect.top - popupRect.top).toBeLessThanOrEqual(8)
})

it('tracks the caret when an overflow-y scroll container scrolls while open', async () => {
  await page.viewport(800, 600)
  await render(<PositioningHarness containerStyle={{ height: 120, overflowY: 'auto' }} />)

  await editor().click()
  await userEvent.keyboard(
    'line 1{Enter}line 2{Enter}line 3{Enter}line 4{Enter}line 5{Enter}line 6{Enter}line 7{Enter}line 8',
  )
  await userEvent.keyboard('{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp} /')
  const firstOption = pickerMenu().getByRole('option', { name: /alpha/ })
  await expect.element(firstOption).toBeVisible()

  const host = page.getByTestId('clipping-host').element()
  const beforeTop = firstOption.element().getBoundingClientRect().top
  host.scrollTop = Math.min(host.scrollHeight, host.scrollTop + 28)
  host.dispatchEvent(new Event('scroll'))

  await expect
    .poll(() => firstOption.element().getBoundingClientRect().top)
    .toBeLessThan(beforeTop - 10)
})

it('dismisses when the trigger scrolls out of view so Enter inserts a newline instead of selecting a hidden option', async () => {
  await page.viewport(800, 600)
  let latestValue = ''
  await render(
    <PositioningHarness
      containerStyle={{ height: 100, overflowY: 'auto' }}
      onValueChange={(next) => {
        latestValue = next
      }}
    />,
  )

  await editor().click()
  await userEvent.keyboard(
    'line 1{Enter}line 2{Enter}line 3{Enter}line 4{Enter}line 5{Enter}line 6{Enter}line 7{Enter}line 8',
  )
  await userEvent.keyboard('{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp} /')
  await expect.element(pickerMenu()).toBeVisible()
  await expect.element(editor()).toHaveAttribute('aria-controls')

  // Scroll the trigger on line 1 completely above the clipping scroll container.
  const host = page.getByTestId('clipping-host').element()
  host.scrollTop = host.scrollHeight
  host.dispatchEvent(new Event('scroll'))

  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor()).not.toHaveAttribute('aria-controls')

  // Pressing Enter now must NOT insert a hidden variable; it preserves `/` and inserts a newline.
  await userEvent.keyboard('{Enter}after')
  await expect.poll(() => latestValue).toContain('line 1 /\nafter')
  expect(editor().element().querySelector('[data-lexical-decorator]')).toBeNull()
})

it('dismisses when a directly scrollable editor scrolls the trigger out of view', async () => {
  await page.viewport(800, 600)
  let latestValue = ''
  await render(
    <PositioningHarness
      containerStyle={{ height: 140, overflow: 'visible' }}
      editorClassName="h-24 overflow-y-auto p-2"
      onValueChange={(next) => {
        latestValue = next
      }}
    />,
  )

  await editor().click()
  await userEvent.keyboard(
    'line 1{Enter}line 2{Enter}line 3{Enter}line 4{Enter}line 5{Enter}line 6{Enter}line 7{Enter}line 8',
  )
  await userEvent.keyboard('{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp} /')
  await expect.element(pickerMenu()).toBeVisible()

  const editable = editor().element()
  editable.scrollTop = editable.scrollHeight
  editable.dispatchEvent(new Event('scroll'))

  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await userEvent.keyboard('{Enter}after')
  await expect.poll(() => latestValue).toContain('line 1 /\nafter')
})

it('repositions immediately when re-opened on a lower line or switched between triggers on different lines', async () => {
  await page.viewport(800, 600)
  await render(<PositioningHarness containerStyle={{ height: 240 }} />)

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/al')
  const alphaOption = pickerMenu().getByRole('option', { name: /alpha/ })
  await expect.element(alphaOption).toBeVisible()
  const firstLineTop = alphaOption.element().getBoundingClientRect().top

  await userEvent.keyboard('{Escape}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()

  await userEvent.keyboard('{Enter}{Enter}{Enter}/be')
  const betaOption = pickerMenu().getByRole('option', { name: /beta/ })
  await expect.element(betaOption).toBeVisible()
  const fourthLineTop = betaOption.element().getBoundingClientRect().top
  expect(fourthLineTop).toBeGreaterThan(firstLineTop + 30)

  // Clicking directly back onto the first line trigger repositions the open popup to line 1.
  const firstLineRect = editor().getByText('/al', { exact: true }).element().getBoundingClientRect()
  await editor().click({
    position: {
      x: firstLineRect.right - editor().element().getBoundingClientRect().left + 4,
      y: firstLineRect.top - editor().element().getBoundingClientRect().top + 4,
    },
  })
  await expect.element(alphaOption).toBeVisible()
  await expect
    .poll(() => alphaOption.element().getBoundingClientRect().top)
    .toBeLessThan(fourthLineTop - 20)
})

it('dismisses on outside click without stealing focus from the clicked control', async () => {
  await page.viewport(800, 600)
  await render(<PositioningHarness />)

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerMenu()).toBeVisible()

  const outside = page.getByRole('button', { name: 'Outside action' })
  await outside.click()
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(outside).toHaveFocus()
})
