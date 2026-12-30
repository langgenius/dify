import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { createNode } from '../../__tests__/fixtures'
import { BlockEnum } from '../../types'
import { stringifyWorkflowClipboardData } from '../../utils/clipboard'
import { setupWorkflowCanvas } from './workflow-canvas-test-env'

function dispatchNativePaste(target: Element, text: string) {
  const clipboardData = new DataTransfer()
  if (text) clipboardData.setData('text/plain', text)
  const event = new ClipboardEvent('paste', {
    clipboardData,
    bubbles: true,
    cancelable: true,
  })
  target.dispatchEvent(event)
  return event
}

const copiedCodeNode = (id = 'copied-code', title = 'Copied Code') =>
  createNode({
    id,
    type: 'default',
    data: {
      type: BlockEnum.Code,
      title,
      desc: '',
      variables: [],
      code_language: 'python3',
      code: '',
      outputs: {},
    },
  })

describe('Workflow canvas native paste in Chromium', () => {
  beforeEach(() => {
    onTestFinished(guardUnexpectedFetch())
  })

  // Real Chromium proves ClipboardEvent/DataTransfer handling on the focused canvas
  // and ensures the production Lexical NoteEditor owns paste inside contentEditable.
  it('pastes serialized workflow nodes through a real ClipboardEvent while leaving NoteEditor paste to Lexical', async () => {
    const incomingNode = copiedCodeNode('incoming-node', 'Incoming node')
    const serialized = stringifyWorkflowClipboardData({ nodes: [incomingNode], edges: [] }, '0.6.0')
    const screen = await setupWorkflowCanvas()

    const note = screen.getByRole('textbox', { name: 'workflow.nodes.note.editor.label' })
    await note.click()
    await expect.element(note).toHaveFocus()
    dispatchNativePaste(note.element(), serialized)
    await expect.element(note).toMatchTextContent('dify-workflow-clipboard')
    expect(screen.graphNodes()).toHaveLength(2)

    const canvas = screen.getByRole('region', { name: 'app.types.workflow' })
    await canvas.click({ position: { x: 650, y: 400 } })
    await expect.element(canvas).toHaveFocus()
    const workflowPasteEvent = dispatchNativePaste(canvas.element(), serialized)
    expect(workflowPasteEvent.defaultPrevented).toBe(true)
    expect(screen.graphNodes()).toHaveLength(3)
    expect(screen.graphNodes().some((node) => node.data.title === 'Incoming node')).toBe(true)
    expect(screen.store.getState().clipboardElements.map((node) => node.id)).toEqual([
      'incoming-node',
    ])
  })
})
