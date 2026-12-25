import type { ComponentProps } from 'react'
import type { TurnstileActions, TurnstileApi, TurnstileRenderOptions } from '../turnstile'
import type { Script } from '@/app/components/base/script'
import type { ResolvedTheme } from '@/features/theme/theme'
import type { Locale } from '@/i18n/locale'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, StrictMode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import Turnstile from '../turnstile'

type ScriptProps = ComponentProps<typeof Script>

const mocks = vi.hoisted(() => ({
  locale: 'en-US' as Locale,
  remove: vi.fn<TurnstileApi['remove']>(),
  render: vi.fn<TurnstileApi['render']>(),
  reset: vi.fn<TurnstileApi['reset']>(),
  scriptProps: undefined as ScriptProps | undefined,
  theme: 'light' as ResolvedTheme,
}))

let turnstileOptions: TurnstileRenderOptions | undefined

// boundary: isolate locale selection to exercise Cloudflare Turnstile language mapping.
vi.mock('#i18n', () => ({
  useLocale: () => mocks.locale,
}))

// boundary: isolate resolved theme to exercise Turnstile dark/light synchronization.
vi.mock('@/features/theme/hooks', () => ({
  useResolvedTheme: () => mocks.theme,
}))

vi.mock('@/app/components/base/script', () => ({
  Script: (props: ScriptProps) => {
    mocks.scriptProps = props
    return null
  },
}))

describe('Turnstile', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.locale = 'en-US'
    mocks.theme = 'light'
    mocks.render.mockReset()
    mocks.remove.mockReset()
    mocks.reset.mockReset()
    mocks.scriptProps = undefined
    turnstileOptions = undefined
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: undefined,
    })
  })

  it('keeps a cached-script widget mounted after Strict Mode replays effects and resets the surviving widget', async () => {
    const mountedWidgets = new Map<string, HTMLElement>()
    const actionsRef = createRef<TurnstileActions>()
    mocks.render.mockImplementation((container: HTMLElement) => {
      const widgetId = `widget-${mocks.render.mock.calls.length}`
      const widget = document.createElement('div')
      widget.setAttribute('role', 'region')
      widget.setAttribute('aria-label', 'Turnstile challenge')
      container.appendChild(widget)
      mountedWidgets.set(widgetId, widget)
      return widgetId
    })
    mocks.remove.mockImplementation((widgetId: string) => {
      mountedWidgets.get(widgetId)?.remove()
      mountedWidgets.delete(widgetId)
    })
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: {
        remove: mocks.remove,
        render: mocks.render,
        reset: mocks.reset,
      },
    })

    render(
      <StrictMode>
        <Turnstile
          actionsRef={actionsRef}
          action="signin_code"
          siteKey="site-key"
          onVerify={vi.fn()}
          onInvalidate={vi.fn()}
        />
      </StrictMode>,
    )

    expect(await screen.findByRole('region', { name: 'Turnstile challenge' })).toBeInTheDocument()
    expect(mocks.scriptProps).toBeUndefined()

    act(() => {
      actionsRef.current?.reset()
    })
    expect(mocks.reset).toHaveBeenCalledWith('widget-2')
  })

  it('shows a recoverable error when the script fails to load', async () => {
    const user = userEvent.setup()
    const onInvalidate = vi.fn()
    const onError = vi.fn()
    render(
      <Turnstile
        action="signin_code"
        siteKey="site-key"
        onVerify={vi.fn()}
        onInvalidate={onInvalidate}
        onError={onError}
      />,
    )
    const initialScriptSrc = mocks.scriptProps?.src

    act(() => {
      mocks.scriptProps?.onError?.(new Event('error'))
    })

    expect(screen.getByRole('alert')).toHaveTextContent('login.turnstile.loadError')
    expect(onInvalidate).not.toHaveBeenCalled()
    expect(onError).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(onError).toHaveBeenCalledTimes(1)
    expect(mocks.scriptProps?.src).not.toBe(initialScriptSrc)

    mocks.render.mockReturnValue('widget-id')
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: {
        remove: mocks.remove,
        render: mocks.render,
        reset: mocks.reset,
      },
    })
    act(() => {
      mocks.scriptProps?.onReady?.()
    })

    await waitFor(() => {
      expect(mocks.render).toHaveBeenCalledTimes(1)
    })
  })

  it('recreates the widget after a challenge error without treating token expiry as a load failure', async () => {
    const user = userEvent.setup()
    const onInvalidate = vi.fn()
    const onError = vi.fn()
    mocks.render.mockImplementation((_container: HTMLElement, options: TurnstileRenderOptions) => {
      turnstileOptions = options
      return 'widget-id'
    })
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: {
        remove: mocks.remove,
        render: mocks.render,
        reset: mocks.reset,
      },
    })
    render(
      <Turnstile
        action="signin_code"
        siteKey="site-key"
        onVerify={vi.fn()}
        onInvalidate={onInvalidate}
        onError={onError}
      />,
    )

    act(() => {
      turnstileOptions?.['expired-callback']()
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(onInvalidate).toHaveBeenCalledTimes(1)
    expect(onError).not.toHaveBeenCalled()

    act(() => {
      turnstileOptions?.['error-callback']('network-error')
    })
    expect(screen.getByRole('alert')).toHaveTextContent('login.turnstile.loadError')
    expect(onInvalidate).toHaveBeenCalledTimes(1)
    expect(onError).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

    expect(mocks.remove).toHaveBeenCalledWith('widget-id')
    expect(mocks.render).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('renders immediately when window.turnstile is already loaded without mounting a duplicate Script', () => {
    mocks.render.mockReturnValue('cached-widget')
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: {
        remove: mocks.remove,
        render: mocks.render,
        reset: mocks.reset,
      },
    })

    render(
      <Turnstile
        action="signin_code"
        siteKey="site-key"
        onVerify={vi.fn()}
        onInvalidate={vi.fn()}
      />,
    )

    expect(mocks.render).toHaveBeenCalledTimes(1)
    expect(mocks.scriptProps).toBeUndefined()
  })

  it('resets the rendered widget in place through actionsRef and recovers even if reset and remove throw', async () => {
    const user = userEvent.setup()
    const onError = vi.fn()
    const actionsRef = createRef<TurnstileActions>()
    mocks.render.mockReturnValue('widget-1')
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: {
        remove: mocks.remove,
        render: mocks.render,
        reset: mocks.reset,
      },
    })

    render(
      <Turnstile
        actionsRef={actionsRef}
        action="signin_code"
        siteKey="site-key"
        onVerify={vi.fn()}
        onInvalidate={vi.fn()}
        onError={onError}
      />,
    )

    act(() => {
      actionsRef.current?.reset()
    })

    expect(mocks.reset).toHaveBeenCalledWith('widget-1')
    expect(mocks.remove).not.toHaveBeenCalled()
    expect(mocks.render).toHaveBeenCalledTimes(1)

    mocks.reset.mockImplementationOnce(() => {
      throw new Error('widget reset failed')
    })
    mocks.remove.mockImplementationOnce(() => {
      throw new Error('widget already removed')
    })

    act(() => {
      actionsRef.current?.reset()
    })

    expect(screen.getByRole('alert')).toHaveTextContent('login.turnstile.loadError')
    expect(onError).toHaveBeenCalledTimes(1)
    expect(mocks.remove).toHaveBeenCalledWith('widget-1')

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(mocks.render).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('syncs Turnstile theme and language, invalidates stale verified tokens on switch, and falls back to auto for unsupported locales', () => {
    const onVerify = vi.fn()
    const onInvalidate = vi.fn()
    mocks.locale = 'zh-Hans'
    mocks.theme = 'dark'
    mocks.render.mockImplementation((_container: HTMLElement, options: TurnstileRenderOptions) => {
      turnstileOptions = options
      return `widget-${mocks.render.mock.calls.length}`
    })
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: {
        remove: mocks.remove,
        render: mocks.render,
        reset: mocks.reset,
      },
    })

    const { rerender } = render(
      <Turnstile
        action="signin_code"
        siteKey="site-key"
        onVerify={onVerify}
        onInvalidate={onInvalidate}
      />,
    )

    expect(turnstileOptions).toMatchObject({
      language: 'zh-cn',
      theme: 'dark',
    })

    act(() => {
      turnstileOptions?.callback('token-1')
    })
    expect(onVerify).toHaveBeenCalledWith('token-1')

    mocks.locale = 'ar-TN'
    mocks.theme = 'light'
    rerender(
      <Turnstile
        action="signin_code"
        siteKey="site-key"
        onVerify={onVerify}
        onInvalidate={onInvalidate}
      />,
    )

    expect(mocks.remove).toHaveBeenCalledWith('widget-1')
    expect(onInvalidate).toHaveBeenCalledTimes(1)
    expect(turnstileOptions).toMatchObject({
      language: 'ar',
      theme: 'light',
    })

    mocks.locale = 'lo-LA'
    rerender(
      <Turnstile
        action="signin_code"
        siteKey="site-key"
        onVerify={onVerify}
        onInvalidate={onInvalidate}
      />,
    )

    expect(mocks.remove).toHaveBeenCalledWith('widget-2')
    expect(onInvalidate).toHaveBeenCalledTimes(1)
    expect(turnstileOptions).toMatchObject({
      language: 'auto',
      theme: 'light',
    })
  })
})
