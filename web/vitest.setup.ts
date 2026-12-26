import type { ChangeEvent } from 'react'
import { afterEach, beforeAll, beforeEach, vi } from 'vite-plus/test'

const hasDocument = typeof document !== 'undefined'

beforeAll(async () => {
  if (hasDocument) await import('@testing-library/jest-dom/vitest')
})

;(
  globalThis as typeof globalThis & {
    BASE_UI_ANIMATIONS_DISABLED: boolean
  }
).BASE_UI_ANIMATIONS_DISABLED = true

if (typeof Element !== 'undefined' && !Element.prototype.getAnimations)
  Element.prototype.getAnimations = () => []

const unexpectedFetchCalls: Parameters<typeof fetch>[] = []
const unexpectedFetchMock = vi.fn((...args: Parameters<typeof fetch>) => {
  unexpectedFetchCalls.push(args)
  return new Promise<Response>(() => {})
}) as typeof fetch
globalThis.fetch = unexpectedFetchMock

const isReactActEnvironment = () =>
  Boolean(
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT?: boolean })
      .IS_REACT_ACT_ENVIRONMENT,
  )

afterEach(async () => {
  // Wrap cleanup in act() to flush pending React scheduler work when RTL was used.
  // This prevents "window is not defined" errors from React 19's scheduler
  // which uses setImmediate/MessageChannel that can fire after DOM cleanup.
  // Guarding on IS_REACT_ACT_ENVIRONMENT avoids loading @testing-library/react
  // (and React/ReactDOM) in non-component unit specs and node-environment specs.
  if (hasDocument && isReactActEnvironment()) {
    const { act, cleanup } = await import('@testing-library/react/pure')
    await act(async () => {
      cleanup()
    })
  }

  if (unexpectedFetchCalls.length) {
    const requests = unexpectedFetchCalls.map(([input]) =>
      input instanceof Request ? input.url : String(input),
    )
    throw new Error(`Unexpected fetch request(s): ${requests.join(', ')}`)
  }
})

// Reduce waitFor's real-timer polling interval from 50ms to 5ms so renderHook and
// non-DOM assertions don't sleep 50ms per poll when MutationObserver never fires.
// Skip when fake timers are active or the caller specifies an explicit interval.
// Registered via lazy vi.mock so specs that don't import RTL pay zero setup cost.
const DEFAULT_WAIT_FOR_INTERVAL_MS = 5

vi.mock('@testing-library/react', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@testing-library/react')>()
  const originalWaitFor = actual.waitFor
  const waitFor: typeof originalWaitFor = (callback, options) =>
    originalWaitFor(
      callback,
      options?.interval === undefined && !vi.isFakeTimers()
        ? { ...options, interval: DEFAULT_WAIT_FOR_INTERVAL_MS }
        : options,
    )
  return {
    ...actual,
    waitFor,
  }
})

// Avoid scheduling a setTimeout(0) per keystroke in user.type() / user.keyboard()
// (especially expensive under vi.useFakeTimers({ shouldAdvanceTime: true }), which
// stalls 20ms per tick). Keep default delay: 0 on pointer/click APIs and flush a
// single trailing tick via RTL's asyncWrapper after type()/keyboard() so components
// scheduling setTimeout(0) or async work in onChange/onKeyDown (e.g. ChatInputArea
// resize, MentionInput dropdown, workflow clipboard paste) settle cleanly without
// act() warnings before the call resolves.
vi.mock('@testing-library/user-event', async (importOriginal) => {
  const [actual, { getConfig }] = await Promise.all([
    importOriginal<typeof import('@testing-library/user-event')>(),
    import('@testing-library/dom'),
  ])
  const originalSetup = actual.default.setup
  type UserEventSetup = typeof originalSetup
  type UserEventOptions = Parameters<UserEventSetup>[0]
  type UserEventInstance = ReturnType<UserEventSetup>

  const flushTrailingTick = () => getConfig().asyncWrapper(() => Promise.resolve())

  const patchUserEventInstance = (
    user: UserEventInstance,
    options?: UserEventOptions,
  ): UserEventInstance => {
    if (options?.delay !== undefined || options?.advanceTimers !== undefined) return user
    const originalSubSetup = user.setup
    const fastUser = originalSubSetup({ delay: null })
    const keyboard: UserEventInstance['keyboard'] = async (...args) => {
      await fastUser.keyboard(...args)
      await flushTrailingTick()
    }
    const type: UserEventInstance['type'] = async (...args) => {
      await fastUser.type(...args)
      await flushTrailingTick()
    }
    return {
      ...user,
      keyboard,
      type,
      setup: (subOptions) =>
        patchUserEventInstance(originalSubSetup(subOptions), {
          ...options,
          ...subOptions,
        }),
    }
  }

  const setup: UserEventSetup = (options) => patchUserEventInstance(originalSetup(options), options)
  const patchedUserEvent = {
    ...actual.default,
    setup,
  }
  return {
    ...actual,
    default: patchedUserEvent,
    userEvent: patchedUserEvent,
  }
})

// mock zustand - auto-resets all stores after each test
// Based on official Zustand testing guide: https://zustand.docs.pmnd.rs/guides/testing
vi.mock('zustand')

// mock react-i18next
vi.mock('react-i18next', async () => {
  const actual = await vi.importActual<typeof import('react-i18next')>('react-i18next')
  const { createReactI18nextMock } = await import('./test/i18n-mock')
  return {
    ...actual,
    ...createReactI18nextMock(),
  }
})

vi.mock('@monaco-editor/react', async () => {
  const { createElement, useEffect, useRef } = await import('react')
  const createEditorMock = () => {
    const focusListeners: Array<() => void> = []
    const blurListeners: Array<() => void> = []

    return {
      getContentHeight: vi.fn(() => 56),
      onDidFocusEditorText: vi.fn((listener: () => void) => {
        focusListeners.push(listener)
        return { dispose: vi.fn() }
      }),
      onDidBlurEditorText: vi.fn((listener: () => void) => {
        blurListeners.push(listener)
        return { dispose: vi.fn() }
      }),
      layout: vi.fn(),
      getAction: vi.fn(() => ({ run: vi.fn() })),
      getModel: vi.fn(() => ({
        getLineContent: vi.fn(() => ''),
      })),
      getPosition: vi.fn(() => ({ lineNumber: 1, column: 1 })),
      focus: vi.fn(() => {
        focusListeners.forEach((listener) => listener())
      }),
      __blur: () => {
        blurListeners.forEach((listener) => listener())
      },
    }
  }

  const monacoMock = {
    editor: {
      setTheme: vi.fn(),
      defineTheme: vi.fn(),
    },
    Range: class {
      startLineNumber: number
      startColumn: number
      endLineNumber: number
      endColumn: number
      constructor(
        startLineNumber: number,
        startColumn: number,
        endLineNumber: number,
        endColumn: number,
      ) {
        this.startLineNumber = startLineNumber
        this.startColumn = startColumn
        this.endLineNumber = endLineNumber
        this.endColumn = endColumn
      }
    },
  }

  const MonacoEditor = ({
    value = '',
    onChange,
    onMount,
    options,
  }: {
    value?: string
    onChange?: (value: string | undefined) => void
    onMount?: (editor: ReturnType<typeof createEditorMock>, monaco: typeof monacoMock) => void
    options?: { readOnly?: boolean }
  }) => {
    const editorRef = useRef<ReturnType<typeof createEditorMock> | null>(null)
    if (!editorRef.current) editorRef.current = createEditorMock()

    useEffect(() => {
      onMount?.(editorRef.current!, monacoMock)
    }, [onMount])

    return createElement('textarea', {
      'data-testid': 'monaco-editor',
      readOnly: options?.readOnly,
      value,
      onChange: (event: ChangeEvent<HTMLTextAreaElement>) => onChange?.(event.target.value),
      onFocus: () => editorRef.current?.focus(),
      onBlur: () => editorRef.current?.__blur(),
    })
  }

  return {
    __esModule: true,
    default: MonacoEditor,
    Editor: MonacoEditor,
    loader: {
      config: vi.fn(),
    },
  }
})

beforeEach(() => {
  unexpectedFetchCalls.length = 0
  vi.mocked(unexpectedFetchMock).mockClear()
  globalThis.fetch = unexpectedFetchMock
  if (typeof localStorage !== 'undefined') localStorage.clear()
})
