import type { EditorProps, OnMount } from '@monaco-editor/react'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import * as React from 'react'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { ThemeProvider } from '@/features/theme/provider'
import CodeEditor from '..'

const deferredChunk = vi.hoisted(() => {
  let resolve!: () => void
  const promise = new Promise<void>((res) => {
    resolve = res
  })
  const loaderConfig = vi.fn()
  const setTheme = vi.fn()
  return { promise, resolve, loaderConfig, setTheme }
})

// boundary: hold async @monaco-editor/react chunk resolution to verify skeleton placeholder and post-load behavior
vi.mock('@monaco-editor/react', async () => {
  await deferredChunk.promise

  const MockEditor = ({ value, onChange, onMount, options, theme }: EditorProps) => {
    const onMountRef = React.useRef(onMount)
    onMountRef.current = onMount

    React.useEffect(() => {
      const editor = {
        getContentHeight: () => 20,
        getAction: () => null,
        onDidFocusEditorText: () => ({ dispose: vi.fn() }),
        onDidBlurEditorText: () => ({ dispose: vi.fn() }),
      } as unknown as Parameters<OnMount>[0]
      const monaco = {
        editor: {
          defineTheme: vi.fn(),
          setTheme: deferredChunk.setTheme,
        },
      } as unknown as Parameters<OnMount>[1]
      onMountRef.current?.(editor, monaco)
    }, [])

    return (
      <textarea
        data-testid="monaco-editor"
        data-theme={theme}
        aria-label="Code editor"
        value={value ?? ''}
        readOnly={options?.readOnly}
        onChange={(e) =>
          onChange?.(e.target.value, {} as Parameters<NonNullable<EditorProps['onChange']>>[1])
        }
      />
    )
  }

  return {
    __esModule: true,
    default: MockEditor,
    Editor: MockEditor,
    loader: { config: deferredChunk.loaderConfig },
  }
})

describe('CodeEditor lazy loading', () => {
  beforeEach(() => {
    localStorage.clear()
    deferredChunk.setTheme.mockClear()
  })

  it('shows the loading skeleton before the Monaco chunk resolves, then configures loader and renders editor', async () => {
    const onChange = vi.fn()
    render(
      <ThemeProvider defaultPreference="light">
        <CodeEditor
          language={CodeLanguage.json}
          value=""
          placeholder="Enter JSON..."
          onChange={onChange}
          noWrapper
        />
      </ThemeProvider>,
    )

    const skeleton = screen.getByTestId('monaco-editor-loading')
    expect(skeleton).toBeInTheDocument()
    expect(skeleton).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByText('Enter JSON...')).toBeInTheDocument()
    expect(screen.queryByTestId('monaco-editor')).not.toBeInTheDocument()
    expect(deferredChunk.loaderConfig).not.toHaveBeenCalled()

    await act(async () => {
      deferredChunk.resolve()
      await Promise.resolve()
    })

    const editor = await screen.findByTestId('monaco-editor')
    expect(screen.queryByTestId('monaco-editor-loading')).not.toBeInTheDocument()
    expect(deferredChunk.loaderConfig).toHaveBeenCalledWith({
      paths: { vs: expect.stringMatching(/\/vs$/) },
    })

    await waitFor(() => {
      expect(editor).toHaveAttribute('data-theme', 'light')
    })

    fireEvent.change(editor, { target: { value: '{"ok":true}' } })
    expect(onChange).toHaveBeenCalledWith('{"ok":true}')
  })

  it('applies dark theme and readOnly options after loading', async () => {
    render(
      <ThemeProvider defaultPreference="dark">
        <CodeEditor language={CodeLanguage.json} value='{"locked":true}' readOnly noWrapper />
      </ThemeProvider>,
    )

    const editor = await screen.findByTestId('monaco-editor')
    expect(editor).toHaveAttribute('readonly')
    await waitFor(() => {
      expect(editor).toHaveAttribute('data-theme', 'vs-dark')
    })
    expect(deferredChunk.setTheme).toHaveBeenCalledWith('vs-dark')
  })
})
