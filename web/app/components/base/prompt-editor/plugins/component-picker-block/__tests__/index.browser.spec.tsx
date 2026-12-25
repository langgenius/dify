import type { LexicalEditor } from 'lexical'
import type { ContextBlockType, QueryBlockType, WorkflowVariableBlockType } from '../../../types'
import type { NodeOutPutVar, Var } from '@/app/components/workflow/types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import { COMMAND_PRIORITY_LOW } from 'lexical'
import { useEffect } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { VarType } from '@/app/components/workflow/types'
import { TestLexicalComposer } from '@/test/lexical'
import { INSERT_CONTEXT_BLOCK_COMMAND } from '../../context-block/commands'
import { CustomTextNode } from '../../custom-text/node'
import { INSERT_QUERY_BLOCK_COMMAND } from '../../query-block/commands'
import { INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND } from '../../workflow-variable-block/commands'
import ComponentPicker from '../index'

const pickerLabel = 'workflow.common.searchVar'

const defaultWorkflowVars: NodeOutPutVar[] = [
  {
    nodeId: 'start-node',
    title: 'Start',
    vars: [
      { variable: 'alpha', type: VarType.string },
      { variable: 'beta', type: VarType.number },
      {
        variable: 'payload',
        type: VarType.object,
        children: [
          { variable: 'allowedField', type: VarType.string },
          { variable: 'blockedField', type: VarType.number },
        ],
      },
    ],
  },
]

function CommandRecorder({
  onInsertVar,
  onInsertContext,
  onInsertQuery,
}: {
  onInsertVar?: (selector: string[]) => void
  onInsertContext?: () => void
  onInsertQuery?: () => void
}) {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    const cleanups: Array<() => void> = []
    if (onInsertVar) {
      cleanups.push(
        editor.registerCommand(
          INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND,
          (payload: string[]) => {
            onInsertVar(payload)
            return true
          },
          COMMAND_PRIORITY_LOW,
        ),
      )
    }
    if (onInsertContext) {
      cleanups.push(
        editor.registerCommand(
          INSERT_CONTEXT_BLOCK_COMMAND,
          () => {
            onInsertContext()
            return true
          },
          COMMAND_PRIORITY_LOW,
        ),
      )
    }
    if (onInsertQuery) {
      cleanups.push(
        editor.registerCommand(
          INSERT_QUERY_BLOCK_COMMAND,
          () => {
            onInsertQuery()
            return true
          },
          COMMAND_PRIORITY_LOW,
        ),
      )
    }
    return () => {
      cleanups.forEach((fn) => fn())
    }
  }, [editor, onInsertContext, onInsertQuery, onInsertVar])

  return null
}

function PickerHarness({
  triggerString = '/',
  extraTriggerString,
  workflowVariableBlock,
  contextBlock,
  queryBlock,
  containerStyle,
  afterEditor,
  onInsertVar,
  onInsertContext,
  onInsertQuery,
}: {
  triggerString?: string
  extraTriggerString?: string
  workflowVariableBlock?: WorkflowVariableBlockType
  contextBlock?: ContextBlockType
  queryBlock?: QueryBlockType
  containerStyle?: React.CSSProperties
  afterEditor?: React.ReactNode
  onInsertVar?: (selector: string[]) => void
  onInsertContext?: () => void
  onInsertQuery?: () => void
}) {
  return (
    <TestLexicalComposer
      initialConfig={{
        namespace: 'component-picker-browser',
        nodes: [CustomTextNode],
        onError: (error: Error, _editor: LexicalEditor) => {
          throw error
        },
      }}
    >
      <button type="button">Outside action</button>
      <div
        data-testid="clipping-host"
        style={{
          position: 'relative',
          width: 320,
          height: 120,
          overflow: 'hidden',
          border: '1px solid #ccc',
          ...containerStyle,
        }}
      >
        <RichTextPlugin
          contentEditable={
            <ContentEditable aria-label="Prompt editor" className="min-h-24 p-2 outline-hidden" />
          }
          placeholder={null}
          ErrorBoundary={LexicalErrorBoundary}
        />
        <CommandRecorder
          onInsertVar={onInsertVar}
          onInsertContext={onInsertContext}
          onInsertQuery={onInsertQuery}
        />
        <ComponentPicker
          triggerString={triggerString}
          workflowVariableBlock={workflowVariableBlock}
          contextBlock={contextBlock}
          queryBlock={queryBlock}
        />
        {extraTriggerString && (
          <ComponentPicker
            triggerString={extraTriggerString}
            workflowVariableBlock={workflowVariableBlock}
            contextBlock={contextBlock}
            queryBlock={queryBlock}
          />
        )}
      </div>
      {afterEditor}
    </TestLexicalComposer>
  )
}

const editor = () => page.getByRole('textbox', { name: 'Prompt editor' })
const pickerMenu = () => page.getByRole('listbox', { name: 'Typeahead menu', exact: true })

it('escapes overflow-hidden clipping and flips/shifts within the viewport', async () => {
  await page.viewport(640, 480)
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      containerStyle={{ position: 'fixed', right: 12, bottom: 12, width: 200, height: 64 }}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/')
  const firstVar = pickerMenu().getByText('alpha')
  await expect.element(firstVar).toBeVisible()

  const hostRect = page.getByTestId('clipping-host').element().getBoundingClientRect()
  const popupRect = firstVar.element().closest('[data-open]')!.getBoundingClientRect()

  // Portalled outside the clipping container, flipped above the bottom-edge caret, and shifted >= 8px from right edge.
  expect(popupRect.top).toBeLessThan(hostRect.top)
  expect(popupRect.top).toBeGreaterThanOrEqual(0)
  expect(popupRect.bottom).toBeLessThanOrEqual(window.innerHeight)
  expect(popupRect.left).toBeGreaterThanOrEqual(8)
  expect(popupRect.right).toBeLessThanOrEqual(window.innerWidth - 8)
})

it('keeps editor focus while typing slash queries and inserts on Enter', async () => {
  await page.viewport(800, 600)
  const onInsertVar = vi.fn()
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      onInsertVar={onInsertVar}
    />,
  )

  await editor().click()
  await userEvent.keyboard('/be')
  await expect.element(pickerMenu().getByText('beta')).toBeVisible()
  await expect.element(editor()).toHaveFocus()
  await expect.element(pickerMenu().getByText('alpha')).not.toBeInTheDocument()

  await userEvent.keyboard('{Enter}')
  await expect.element(pickerMenu().getByText('beta')).not.toBeInTheDocument()
  expect(onInsertVar).toHaveBeenCalledWith(['start-node', 'beta'])
})

it('focuses the variable search input in brace mode and dismisses cleanly on outside click without stealing focus', async () => {
  await page.viewport(800, 600)
  await render(
    <PickerHarness
      triggerString="{"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
    />,
  )

  await editor().click()
  await userEvent.keyboard('{{')
  const search = pickerMenu().getByRole('searchbox', { name: pickerLabel })
  await expect.element(search).toBeVisible()

  // Clicking back on the first line after `{` keeps the trigger matched and the picker open.
  await editor().click({ position: { x: 40, y: 14 } })
  await expect.element(search).toBeVisible()

  // Clicking outside while focus is still in the editor exercises Base UI outside-press dismissal without stealing focus.
  const outside = page.getByRole('button', { name: 'Outside action' })
  await outside.click()
  await expect.element(search).not.toBeInTheDocument()
  await expect.element(outside).toHaveFocus()

  // Re-open, focus searchbox, filter variables, and dismiss via outside click.
  await editor().click({ position: { x: 40, y: 14 } })
  await userEvent.keyboard('{Backspace}{{')
  await expect.element(search).toBeVisible()
  await search.click()
  await expect.element(search).toHaveFocus()
  await search.fill('alpha')
  await expect.element(pickerMenu().getByText('alpha')).toBeVisible()
  await expect.element(pickerMenu().getByText('beta')).not.toBeInTheDocument()

  await outside.click()
  await expect.element(search).not.toBeInTheDocument()
  await expect.element(outside).toHaveFocus()
})

it('supports keyboard navigation on listbox options and closes on Escape', async () => {
  await page.viewport(800, 600)
  const onInsertContext = vi.fn()
  const onInsertQuery = vi.fn()
  await render(
    <PickerHarness
      triggerString="/"
      contextBlock={{ show: true, selectable: true }}
      queryBlock={{ show: true, selectable: true }}
      onInsertContext={onInsertContext}
      onInsertQuery={onInsertQuery}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/')
  const options = pickerMenu().getByRole('option')
  await expect.element(options.first()).toHaveAttribute('aria-selected', 'true')
  await expect.element(editor()).toHaveFocus()
  await expect
    .poll(() => {
      const controlledId = editor().element().getAttribute('aria-controls')
      return controlledId
        ? document.getElementById(controlledId)?.contains(options.first().element())
        : false
    })
    .toBe(true)

  await userEvent.keyboard('{ArrowDown}')
  await expect.element(options.nth(1)).toHaveAttribute('aria-selected', 'true')
  await userEvent.keyboard('{Enter}')
  await expect.element(options.first()).not.toBeInTheDocument()
  expect(onInsertQuery).toHaveBeenCalledOnce()
  expect(onInsertContext).not.toHaveBeenCalled()

  // Re-open and dismiss with Escape.
  await userEvent.keyboard(' /')
  await expect.element(options.first()).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(options.first()).not.toBeInTheDocument()
})

it('keeps the picker open when interacting with a nested object-variable popover and inserts allowed child vars', async () => {
  await page.viewport(960, 640)
  const onInsertVar = vi.fn()
  const filterVar = (variable: Var) => variable.type === VarType.string
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{
        show: true,
        variables: defaultWorkflowVars,
        filterVar,
      }}
      onInsertVar={onInsertVar}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/')
  await expect.element(pickerMenu().getByText('payload')).toBeVisible()

  await pickerMenu().getByText('payload').hover()
  const allowedField = page.getByText('allowedField', { exact: true })
  await expect.element(allowedField).toBeVisible()

  // Clicking a filtered-out child keeps the parent picker open, and Escape still dismisses both popovers.
  const blockedField = page.getByText('blockedField', { exact: true })
  await blockedField.click()
  expect(onInsertVar).not.toHaveBeenCalled()
  await expect.element(pickerMenu().getByText('payload')).toBeVisible()

  await userEvent.keyboard('{Escape}')
  await expect.element(pickerMenu().getByText('payload')).not.toBeInTheDocument()
  await expect.element(allowedField).not.toBeInTheDocument()
  await expect.element(editor()).toHaveFocus()

  // Re-open, hover object var, and click an allowed child to insert its full selector.
  await userEvent.keyboard('{Backspace}/')
  await expect.element(pickerMenu().getByText('payload')).toBeVisible()
  await pickerMenu().getByText('payload').hover()
  await expect.element(allowedField).toBeVisible()
  await allowedField.click()
  expect(onInsertVar).toHaveBeenCalledWith(['start-node', 'payload', 'allowedField'])
  await expect.element(pickerMenu().getByText('payload')).not.toBeInTheDocument()
})

it('tracks the caret when an overflow-y scroll container scrolls while the picker is open', async () => {
  await page.viewport(800, 600)
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      containerStyle={{ height: 120, overflowY: 'auto' }}
    />,
  )

  await editor().click()
  await userEvent.keyboard(
    'line 1{Enter}line 2{Enter}line 3{Enter}line 4{Enter}line 5{Enter}line 6{Enter}line 7{Enter}line 8',
  )
  await userEvent.keyboard('{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp} /')
  const firstAlpha = pickerMenu().getByText('alpha')
  await expect.element(firstAlpha).toBeVisible()

  const host = page.getByTestId('clipping-host').element()
  const beforeTop = firstAlpha.element().getBoundingClientRect().top
  host.scrollTop = Math.min(host.scrollHeight, host.scrollTop + 28)
  host.dispatchEvent(new Event('scroll'))

  await expect
    .poll(() => firstAlpha.element().getBoundingClientRect().top)
    .toBeLessThan(beforeTop - 10)
})

it('repositions visibly when re-opened on a lower line in the editor', async () => {
  await page.viewport(800, 600)
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      containerStyle={{ height: 240 }}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/')
  const firstAlpha = pickerMenu().getByText('alpha')
  await expect.element(firstAlpha).toBeVisible()
  const firstTop = firstAlpha.element().getBoundingClientRect().top

  await userEvent.keyboard('{Escape}')
  await expect.element(firstAlpha).not.toBeInTheDocument()

  await userEvent.keyboard('{Backspace}{Enter}{Enter}{Enter}/')
  await expect.element(firstAlpha).toBeVisible()
  const secondTop = firstAlpha.element().getBoundingClientRect().top

  expect(secondTop).toBeGreaterThan(firstTop + 20)
})

it('does not loop aria-controls when both slash and brace pickers open simultaneously', async () => {
  await page.viewport(800, 600)
  await render(
    <PickerHarness
      triggerString="/"
      extraTriggerString="{"
      contextBlock={{ show: true }}
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/{{')

  await expect.element(page.getByRole('searchbox', { name: pickerLabel })).toBeVisible()

  const controlledId = editor().element().getAttribute('aria-controls')
  expect(controlledId).toBeTruthy()
  expect(controlledId).not.toBe('typeahead-menu')
  const controlledListbox = controlledId ? document.getElementById(controlledId) : null
  expect(controlledListbox).not.toBeNull()
  expect(controlledListbox).toHaveAttribute('role', 'listbox')

  await userEvent.keyboard('{Escape}')
})

it('keeps focus inside the slash picker when tabbing into choices and closes when tabbing past them', async () => {
  await page.viewport(800, 600)
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      afterEditor={<button type="button">After editor</button>}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/')
  const firstOption = pickerMenu().getByRole('button', { name: /alpha/ })
  await expect.element(firstOption).toBeVisible()

  await userEvent.keyboard('{Tab}')
  await expect.element(firstOption).toHaveFocus()

  await vi.advanceTimersByTimeAsync(250)
  await expect.element(firstOption).toBeVisible()
  await expect.element(firstOption).toHaveFocus()

  await userEvent.keyboard('{Tab}')
  await expect.element(pickerMenu().getByRole('button', { name: /beta/ })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(pickerMenu().getByRole('button', { name: /payload/ })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(page.getByRole('button', { name: 'After editor' })).toHaveFocus()
  await expect.element(pickerMenu()).not.toBeInTheDocument()
})

it('repositions the open picker when moving from a slash match on line three to line one', async () => {
  await page.viewport(800, 600)
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      containerStyle={{ height: 240 }}
    />,
  )

  await editor().click({ position: { x: 10, y: 12 } })
  await userEvent.keyboard('/old')
  await expect.element(pickerMenu()).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()

  await userEvent.keyboard('{Enter}{Enter}/new')
  await expect.element(pickerMenu()).toBeVisible()
  const lineThreeTop = pickerMenu().element().getBoundingClientRect().top

  const lineOneMatch = editor().getByText('/old')
  const lineOneRect = lineOneMatch.element().getBoundingClientRect()
  await lineOneMatch.click({
    position: {
      x: Math.max(1, Math.floor(lineOneRect.width - 1)),
      y: Math.floor(lineOneRect.height / 2),
    },
  })

  await expect.element(pickerMenu()).toBeVisible()
  await expect
    .poll(() => pickerMenu().element().getBoundingClientRect().top)
    .toBeLessThan(lineThreeTop - 20)
})
