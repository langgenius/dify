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
  workflowVariableBlock,
  contextBlock,
  queryBlock,
  containerStyle,
  onInsertVar,
  onInsertContext,
  onInsertQuery,
}: {
  triggerString?: string
  workflowVariableBlock?: WorkflowVariableBlockType
  contextBlock?: ContextBlockType
  queryBlock?: QueryBlockType
  containerStyle?: React.CSSProperties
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
      </div>
    </TestLexicalComposer>
  )
}

const editor = () => page.getByRole('textbox', { name: 'Prompt editor' })
const pickerDialog = () => page.getByRole('dialog', { name: pickerLabel })

it('escapes overflow-hidden clipping and flips/shifts within the viewport', async () => {
  await page.viewport(640, 480)
  await render(
    <PickerHarness
      triggerString="/"
      workflowVariableBlock={{ show: true, variables: defaultWorkflowVars }}
      containerStyle={{ position: 'fixed', right: 12, bottom: 12, width: 200, height: 64 }}
    />,
  )

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerDialog()).toBeVisible()

  const hostRect = page.getByTestId('clipping-host').element().getBoundingClientRect()
  const popupRect = pickerDialog().element().getBoundingClientRect()

  // Portalled outside the clipping container, flipped above the bottom-edge caret, and shifted >= 8px from right edge.
  expect(popupRect.top).toBeLessThan(hostRect.top)
  expect(popupRect.top).toBeGreaterThanOrEqual(0)
  expect(popupRect.bottom).toBeLessThanOrEqual(window.innerHeight)
  expect(popupRect.left).toBeGreaterThanOrEqual(8)
  expect(popupRect.right).toBeLessThanOrEqual(window.innerWidth - 8)
})

it('keeps editor focus while typing slash queries and allows searching in brace mode', async () => {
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
  await expect.element(pickerDialog()).toBeVisible()
  await expect.element(editor()).toHaveFocus()
  await expect.element(pickerDialog().getByText('beta')).toBeVisible()
  await expect.element(pickerDialog().getByText('alpha')).not.toBeInTheDocument()

  await userEvent.keyboard('{Enter}')
  await expect.element(pickerDialog()).not.toBeInTheDocument()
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
  await expect.element(pickerDialog()).toBeVisible()

  // Clicking back on the first line after `{` keeps the trigger matched and the picker open.
  await editor().click({ position: { x: 40, y: 14 } })
  await expect.element(pickerDialog()).toBeVisible()

  const search = pickerDialog().getByRole('searchbox', { name: pickerLabel })
  await search.click()
  await expect.element(search).toHaveFocus()
  await search.fill('alpha')
  await expect.element(pickerDialog().getByText('alpha')).toBeVisible()
  await expect.element(pickerDialog().getByText('beta')).not.toBeInTheDocument()

  // Clicking outside closes the picker and lets focus remain on the clicked outside button.
  const outside = page.getByRole('button', { name: 'Outside action' })
  await outside.click()
  await expect.element(pickerDialog()).not.toBeInTheDocument()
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

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerDialog()).toBeVisible()
  const listbox = pickerDialog().getByRole('listbox', { name: pickerLabel })
  await expect.element(listbox).toBeVisible()
  await expect.element(editor()).toHaveFocus()

  await userEvent.keyboard('{ArrowDown}')
  await userEvent.keyboard('{Enter}')
  await expect.element(pickerDialog()).not.toBeInTheDocument()
  expect(onInsertQuery).toHaveBeenCalledOnce()
  expect(onInsertContext).not.toHaveBeenCalled()

  // Re-open and dismiss with Escape.
  await userEvent.keyboard(' /')
  await expect.element(pickerDialog()).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(pickerDialog()).not.toBeInTheDocument()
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

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerDialog()).toBeVisible()

  await pickerDialog().getByText('payload').hover()
  const allowedField = page.getByText('allowedField', { exact: true })
  await expect.element(allowedField).toBeVisible()

  // Clicking a filtered-out child keeps the parent picker open.
  const blockedField = page.getByText('blockedField', { exact: true })
  await blockedField.click()
  expect(onInsertVar).not.toHaveBeenCalled()
  await expect.element(pickerDialog()).toBeVisible()

  // Clicking an allowed child inserts its full selector and closes the picker.
  await allowedField.click()
  expect(onInsertVar).toHaveBeenCalledWith(['start-node', 'payload', 'allowedField'])
  await expect.element(pickerDialog()).not.toBeInTheDocument()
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

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerDialog()).toBeVisible()
  const firstTop = pickerDialog().element().getBoundingClientRect().top

  await userEvent.keyboard('{Escape}')
  await expect.element(pickerDialog()).not.toBeInTheDocument()

  await userEvent.keyboard('{Backspace}{Enter}{Enter}{Enter}/')
  await expect.element(pickerDialog()).toBeVisible()
  const secondTop = pickerDialog().element().getBoundingClientRect().top

  expect(secondTop).toBeGreaterThan(firstTop + 20)
})
