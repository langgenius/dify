import type { OnMount } from '@monaco-editor/react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { assert } from 'vite-plus/test'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import CodeEditor from '..'

const jsonObjectSchema = {
  type: 'object',
  properties: {
    id: { type: 'string' },
    name: { type: 'string' },
  },
  required: ['id', 'name'],
}

describe('CodeEditor', () => {
  it('serializes object JSON values so Monaco receives text instead of a buffer factory', async () => {
    render(<CodeEditor language={CodeLanguage.json} value={jsonObjectSchema} noWrapper />)

    expect(await screen.findByTestId('monaco-editor')).toHaveValue(
      JSON.stringify(jsonObjectSchema, null, 2),
    )
  })

  it('does not measure content after the editor unmounts with a resize pending', async () => {
    const onMount = vi.fn<OnMount>()
    const onChange = vi.fn()
    const { unmount } = render(
      <CodeEditor
        language={CodeLanguage.json}
        value={jsonObjectSchema}
        onMount={onMount}
        onChange={onChange}
        noWrapper
      />,
    )
    const monacoEditor = await screen.findByTestId('monaco-editor')
    await waitFor(() => {
      assert(onMount.mock.lastCall?.[0])
    })
    const editor = onMount.mock.lastCall?.[0]
    assert(editor)
    const getContentHeight = vi.spyOn(editor, 'getContentHeight')

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      // Deliver Monaco's change event without advancing the resize timer.
      fireEvent.change(monacoEditor, { target: { value: '' } })
      expect(onChange).toHaveBeenCalledWith('')

      unmount()
      getContentHeight.mockClear()
      vi.runOnlyPendingTimers()

      expect(getContentHeight).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })
})
