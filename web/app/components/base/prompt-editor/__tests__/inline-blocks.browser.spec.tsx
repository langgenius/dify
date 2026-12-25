import type { NodeOutPutVar } from '@/app/components/workflow/types'
import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import ReactFlow, { ReactFlowProvider } from 'reactflow'
import { page, server, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createTestQueryClient } from '@/test/query-client'
import PromptEditor from '../index'

const modifier = server.platform === 'darwin' ? 'Meta' : 'Control'

const availableVariables: NodeOutPutVar[] = [
  {
    nodeId: 'start',
    title: 'Start',
    vars: [
      { variable: 'alpha', type: VarType.string },
      { variable: 'beta', type: VarType.string },
    ],
  },
]

function InlineBlocksHarness({
  initialValue = '',
  compact = true,
  withWorkflowCanvas = false,
}: {
  initialValue?: string
  compact?: boolean
  withWorkflowCanvas?: boolean
}) {
  const [queryClient] = useState(() => {
    const client = createTestQueryClient()
    seedModelProviderQueries(client)
    return client
  })
  const [value, setValue] = useState(initialValue)

  return (
    <QueryClientProvider client={queryClient}>
      <ReactFlowProvider>
        <EventEmitterContextProvider>
          <div className="p-6">
            {withWorkflowCanvas && (
              <div id="workflow-container" style={{ width: 800, height: 300 }}>
                <ReactFlow nodes={[]} edges={[]} />
              </div>
            )}
            <PromptEditor
              aria-label="Prompt editor"
              compact={compact}
              className="min-h-20"
              value={value}
              onChange={setValue}
              contextBlock={{ show: true, selectable: true, canNotAddContext: true }}
              queryBlock={{ show: true, selectable: true }}
              historyBlock={{ show: true, selectable: true }}
              workflowVariableBlock={{
                show: true,
                variables: availableVariables,
                workflowNodesMap: {
                  start: {
                    title: 'Start',
                    type: BlockEnum.Start,
                    position: { x: 420, y: 180 },
                    width: 240,
                    height: 80,
                  },
                },
              }}
            />
            <button type="button">After editor</button>
            <output aria-label="Editor value">{value}</output>
          </div>
        </EventEmitterContextProvider>
      </ReactFlowProvider>
    </QueryClientProvider>
  )
}

const editor = () => page.getByRole('textbox', { name: 'Prompt editor' })
const pickerMenu = () => page.getByRole('listbox', { name: 'Typeahead menu', exact: true })
const valueOutput = () => page.getByRole('status', { name: 'Editor value' })

async function expectValue(expected: string) {
  await expect.element(valueOutput()).toBeInTheDocument()
  await expect.poll(() => valueOutput().element().textContent).toBe(expected)
}

it('places the caret strictly after the inserted block without injecting unwanted trailing spaces', async () => {
  await page.viewport(800, 600)
  await render(<InlineBlocksHarness />)

  // Empty editor: `/` -> Enter inserts exact token, immediate typing lands strictly after the chip.
  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expectValue('{{#start.alpha#}}')

  await userEvent.keyboard(' then /be')
  await expect.element(pickerMenu().getByRole('option', { name: /beta/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expectValue('{{#start.alpha#}} then {{#start.beta#}}')

  await userEvent.keyboard(' done')
  await expectValue('{{#start.alpha#}} then {{#start.beta#}} done')
})

it('preserves exact surrounding text in mid-sentence and URL templates and undoes atomically', async () => {
  await page.viewport(800, 600)
  await render(<InlineBlocksHarness initialValue="Review  now" />)

  // Mid-sentence insertion keeps surrounding whitespace intact and caret right after the block.
  await editor().click()
  await userEvent.keyboard('{Home}{ArrowRight>7/}/')
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expectValue('Review {{#start.alpha#}} now')
  await userEvent.keyboard(' next')
  await expectValue('Review {{#start.alpha#}} next now')

  // URL template with `{` and adjacent `/`: no leading or trailing space injected.
  await userEvent.keyboard(`{${modifier}>}a{/${modifier}}{Backspace}`)
  await userEvent.keyboard('https://api//v1{ArrowLeft>3/}{{al')
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expectValue('https://api/{{#start.alpha#}}/v1')
  await userEvent.keyboard('-prod')
  await expectValue('https://api/{{#start.alpha#}}-prod/v1')

  // Single Cmd/Ctrl+Z atomically undoes a variable insertion back to the trigger text.
  await userEvent.keyboard(`{${modifier}>}a{/${modifier}}{Backspace}`)
  await userEvent.keyboard('/')
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expectValue('{{#start.alpha#}}')
  await userEvent.keyboard(`{${modifier}>}z{/${modifier}}`)
  await expectValue('/')
})

it('keeps inline chips unified at 20px height and free of outline or layout shift when selected', async () => {
  await page.viewport(800, 600)
  await render(
    <InlineBlocksHarness initialValue="{{#start.alpha#}} {{#context#}} {{#query#}} {{#histories#}} " />,
  )

  const alphaChip = editor().getByText('alpha', { exact: true })
  const contextChip = editor().getByText('common.promptEditor.context.item.title')
  const queryChip = editor().getByText('common.promptEditor.query.item.title')
  const historyChip = editor().getByText('common.promptEditor.history.item.title')

  await expect.element(alphaChip).toBeVisible()
  await expect.element(contextChip).toBeVisible()
  await expect.element(queryChip).toBeVisible()
  await expect.element(historyChip).toBeVisible()

  // All inline chips share the same unified 20px height (h-5) matching compact line-height.
  const chipBoxes = [alphaChip, contextChip, queryChip, historyChip].map((locator) => {
    const host = locator.element().closest('span.inline-flex') as HTMLElement
    return host.getBoundingClientRect()
  })
  for (const box of chipBoxes) expect(Math.round(box.height)).toBe(20)

  // Selecting and deselecting a variable chip with ArrowLeft/ArrowRight paints no outline and causes zero layout shift.
  await editor().click()
  await userEvent.keyboard('{Home}')
  const chipRoot = alphaChip.element().closest('span.inline-flex')?.firstElementChild as HTMLElement
  const beforeRect = chipRoot.getBoundingClientRect()

  await userEvent.keyboard('{ArrowRight}')
  const selectedStyle = getComputedStyle(chipRoot)
  const selectedRect = chipRoot.getBoundingClientRect()
  expect(selectedStyle.outlineStyle).toBe('none')
  expect(selectedRect.width).toBeCloseTo(beforeRect.width, 1)
  expect(selectedRect.height).toBeCloseTo(beforeRect.height, 1)

  await userEvent.keyboard('{ArrowRight}')
  const afterRect = chipRoot.getBoundingClientRect()
  expect(afterRect.width).toBeCloseTo(beforeRect.width, 1)
  expect(afterRect.height).toBeCloseTo(beforeRect.height, 1)
})

it('keeps non-interactive inline chips out of the Tab order while supporting Arrow+Enter canvas jump', async () => {
  await page.viewport(960, 640)
  await render(
    <InlineBlocksHarness
      initialValue="{{#start.alpha#}} {{#context#}} {{#query#}} "
      withWorkflowCanvas
    />,
  )

  const alphaChip = editor().getByText('alpha', { exact: true })
  await expect.element(alphaChip).toBeVisible()

  // Tab skips inline chips directly to the next focusable control outside the editor.
  await editor().click()
  await userEvent.keyboard('{Tab}')
  await expect.element(page.getByRole('button', { name: 'After editor' })).toHaveFocus()

  // Keyboard selection via ArrowRight + Enter triggers the same ReactFlow canvas jump as click.
  const viewport = document.querySelector('.react-flow__viewport') as HTMLElement
  const initialTransform = viewport.style.transform
  await editor().click()
  await userEvent.keyboard('{Home}{ArrowRight}{Enter}')
  await expect.poll(() => viewport.style.transform).not.toBe(initialTransform)
})
