import type { EditorProps, OnMount } from '@monaco-editor/react'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import * as React from 'react'
import { ThemeProvider } from '@/features/theme/provider'
import CodeEditor from '../code-editor'

const deferredChunk = vi.hoisted(() => {
  let resolve!: () => void
  const promise = new Promise<void>((res) => {
    resolve = res
  })
  const loaderConfig = vi.fn()
  const defineTheme = vi.fn()
  const setTheme = vi.fn()
  return { promise, resolve, loaderConfig, defineTheme, setTheme }
})

// boundary: hold async @monaco-editor/react chunk resolution to verify skeleton placeholder and post-load behavior
vi.mock('@monaco-editor/react', async () => {
  await deferredChunk.promise

  const MockEditor = ({ value, onChange, onMount, options, theme }: EditorProps) => {
    const onMountRef = React.useRef(onMount)
    onMountRef.current = onMount

    React.useEffect(() => {
      const editor = {
        getAction: () => null,
        onDidFocusEditorText: () => ({ dispose: vi.fn() }),
        onDidBlurEditorText: () => ({ dispose: vi.fn() }),
        layout: vi.fn(),
      } as unknown as Parameters<OnMount>[0]
      const monaco = {
        editor: {
          defineTheme: deferredChunk.defineTheme,
          setTheme: deferredChunk.setTheme,
        },
      } as unknown as Parameters<OnMount>[1]
      onMountRef.current?.(editor, monaco)
    }, [])

    return (
      <textarea
        data-testid="monaco-editor"
        data-theme={theme}
        aria-label="JSON schema editor"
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

describe('JsonSchemaConfigModal CodeEditor lazy loading', () => {
  beforeEach(() => {
    localStorage.clear()
    deferredChunk.defineTheme.mockClear()
    deferredChunk.setTheme.mockClear()
  })

  it('shows the loading skeleton before resolving Monaco, then mounts and forwards updates', async () => {
    const onUpdate = vi.fn()
    render(
      <ThemeProvider defaultPreference="light">
        <CodeEditor value='{"type":"object"}' onUpdate={onUpdate} />
      </ThemeProvider>,
    )

    const skeleton = screen.getByTestId('monaco-editor-loading')
    expect(skeleton).toBeInTheDocument()
    expect(skeleton).toHaveAttribute('aria-busy', 'true')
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
    expect(deferredChunk.defineTheme).toHaveBeenCalledWith('light-theme', expect.any(Object))
    expect(deferredChunk.defineTheme).toHaveBeenCalledWith('dark-theme', expect.any(Object))

    await waitFor(() => {
      expect(editor).toHaveAttribute('data-theme', 'light-theme')
    })

    fireEvent.change(editor, { target: { value: '{"type":"string"}' } })
    expect(onUpdate).toHaveBeenCalledWith('{"type":"string"}')
  })

  it('applies dark-theme and readOnly options after loading', async () => {
    render(
      <ThemeProvider defaultPreference="dark">
        <CodeEditor value='{"type":"object"}' readOnly />
      </ThemeProvider>,
    )

    const editor = await screen.findByTestId('monaco-editor')
    expect(editor).toHaveAttribute('readonly')
    await waitFor(() => {
      expect(editor).toHaveAttribute('data-theme', 'dark-theme')
    })
  })
})
