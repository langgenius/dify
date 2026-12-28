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
import PromptEditor from '../index'

const availableVariables: NodeOutPutVar[] = [
  {
    nodeId: 'start',
    title: 'Start',
    vars: [
      { variable: 'i', type: VarType.string },
      { variable: 'j', type: VarType.string },
      { variable: 'k', type: VarType.string },
      { variable: 'query', type: VarType.string },
    ],
  },
]

function VariablePickerEditor({ batchChanges }: { batchChanges: boolean }) {
  const [queryClient] = useState(() => {
    const client = createTestQueryClient()
    seedModelProviderQueries(client)
    return client
  })
  const [value, setValue] = useState('')

  return (
    <QueryClientProvider client={queryClient}>
      <ReactFlowProvider>
        <EventEmitterContextProvider>
          <PromptEditor
            aria-label="Form content"
            batchChanges={batchChanges}
            className="min-h-20"
            value={value}
            onChange={setValue}
            workflowVariableBlock={{
              show: true,
              variables: availableVariables,
              workflowNodesMap: { start: { title: 'Start', type: BlockEnum.Start } },
            }}
          />
          <output aria-label="Form value">{value}</output>
        </EventEmitterContextProvider>
      </ReactFlowProvider>
    </QueryClientProvider>
  )
}

const pickerMenu = () => page.getByRole('listbox', { name: 'Typeahead menu', exact: true })

async function openBracePicker({ batchChanges = false } = {}) {
  await render(<VariablePickerEditor batchChanges={batchChanges} />)
  const editor = page.getByRole('textbox', { name: 'Form content' })
  await editor.click()
  await userEvent.keyboard('{{')
  await expect.element(pickerMenu().getByRole('option', { name: /^i\b/ })).toBeVisible()
  await expect.element(pickerMenu().getByRole('searchbox')).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  return editor
}

async function expectFormValue(text: string) {
  const value = page.getByRole('status', { name: 'Form value' })
  await expect.element(value).toBeInTheDocument()
  await expect.poll(() => value.element().textContent).toBe(text)
}

it('submits the default variable from the brace picker without adding a newline', async () => {
  const editor = await openBracePicker()
  await userEvent.keyboard('{Enter}')

  await expectFormValue('{{#start.i#}}')
  await expect.element(editor.getByText('i', { exact: true })).toBeVisible()
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  await userEvent.keyboard(' continued')
  await expectFormValue('{{#start.i#}} continued')
})

it('submits the variable chosen with arrow keys in the brace picker', async () => {
  await openBracePicker()
  await userEvent.keyboard('{ArrowDown}')
  await userEvent.keyboard('{ArrowDown}')
  await userEvent.keyboard('{ArrowUp}')
  await userEvent.keyboard('{Enter}')

  await expectFormValue('{{#start.j#}}')
})

it('filters inline as the user types after { and submits the match', async () => {
  const editor = await openBracePicker()
  await userEvent.keyboard('j')
  await expect.element(pickerMenu().getByRole('option', { name: /^j\b/ })).toBeVisible()
  await expect.element(pickerMenu().getByRole('option', { name: /^i\b/ })).not.toBeInTheDocument()
  await userEvent.keyboard('{Enter}')

  await expectFormValue('{{#start.j#}}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
})

it('keeps inline brace filtering active when a batched prompt change reaches the form', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const editor = await openBracePicker({ batchChanges: true })
  await userEvent.keyboard('qu')
  await expect.element(pickerMenu().getByRole('option', { name: /^query\b/ })).toBeVisible()

  await vi.advanceTimersByTimeAsync(250)
  await expectFormValue('{qu')
  await expect.element(editor).toHaveFocus()
  await expect.element(pickerMenu().getByRole('option', { name: /^query\b/ })).toBeVisible()
  await userEvent.keyboard('ery')
  await expect.element(pickerMenu().getByRole('option', { name: /^query\b/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')

  await vi.advanceTimersByTimeAsync(250)
  await expectFormValue('{{#start.query#}}')
  await expect.element(editor).toHaveFocus()
})

it('ignores composing navigation and Enter events in the brace picker', async () => {
  const editor = await openBracePicker()
  editor.element().dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
  for (const key of ['ArrowDown', 'Enter']) {
    editor
      .element()
      .dispatchEvent(
        new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, isComposing: true }),
      )
  }
  editor
    .element()
    .dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '' }))
  await expectFormValue('{')
  await expect.element(pickerMenu()).toBeVisible()
  await userEvent.keyboard('{Enter}')

  await expectFormValue('{{#start.i#}}')
})

it('allows normal Enter editing after dismissing the brace picker', async () => {
  const editor = await openBracePicker()
  await userEvent.keyboard('{Escape}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  await expectFormValue('{\n')
})
