import type { ComponentType, ReactNode } from 'react'
import { act, render, screen } from '@testing-library/react'
import { Component, Suspense } from 'react'
import { createDeferred } from '@/test/deferred'
import { preloadable } from '../preloadable'

const createPanel = () => preloadable(async () => ({ default: () => <p>Loaded panel</p> }))

class ErrorBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { hasError: boolean }
> {
  override state = { hasError: false }

  static getDerivedStateFromError() {
    return { hasError: true }
  }

  override render() {
    if (this.state.hasError) return this.props.fallback
    return this.props.children
  }
}

it('shows the fallback until a component that was not preloaded arrives', async () => {
  const Panel = createPanel()
  render(
    <Suspense fallback="Loading">
      <Panel />
    </Suspense>,
  )
  expect(screen.getByText('Loading')).toBeInTheDocument()
  expect(await screen.findByText('Loaded panel')).toBeInTheDocument()
})

it('renders a preloaded component without showing the fallback', async () => {
  const Panel = createPanel()
  Panel.preload()
  await vi.waitFor(() => expect(Panel.isLoaded()).toBe(true))
  render(
    <Suspense fallback="Loading">
      <Panel />
    </Suspense>,
  )
  expect(screen.queryByText('Loading')).not.toBeInTheDocument()
  expect(screen.getByText('Loaded panel')).toBeInTheDocument()
})

it('deduplicates concurrent preload calls and renders mounted while loading', async () => {
  const deferred = createDeferred<{ default: ComponentType<object> }>()
  const importComponent = vi.fn(() => deferred.promise)
  const Panel = preloadable(importComponent)

  Panel.preload()
  Panel.preload()
  expect(importComponent).toHaveBeenCalledTimes(1)

  render(
    <Suspense fallback="Loading">
      <Panel />
    </Suspense>,
  )
  expect(screen.getByText('Loading')).toBeInTheDocument()
  expect(importComponent).toHaveBeenCalledTimes(1)

  await act(async () => {
    deferred.resolve({ default: () => <p>Shared load</p> })
    await deferred.promise
  })

  expect(await screen.findByText('Shared load')).toBeInTheDocument()
  expect(Panel.isLoaded()).toBe(true)
  expect(importComponent).toHaveBeenCalledTimes(1)
})

it('recovers on retry after an initial failed mount import', async () => {
  const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
  const importComponent = vi
    .fn<() => Promise<{ default: ComponentType<object> }>>()
    .mockRejectedValue(new Error('Chunk load failed'))
  const Panel = preloadable(importComponent)

  try {
    const { unmount } = render(
      <ErrorBoundary fallback="Failed">
        <Suspense fallback="Loading">
          <Panel />
        </Suspense>
      </ErrorBoundary>,
    )

    expect(await screen.findByText('Failed')).toBeInTheDocument()
    expect(Panel.isLoaded()).toBe(false)
    unmount()

    const callsBeforeRetry = importComponent.mock.calls.length
    importComponent.mockResolvedValue({ default: () => <p>Recovered panel</p> })

    render(
      <ErrorBoundary fallback="Failed">
        <Suspense fallback="Loading">
          <Panel />
        </Suspense>
      </ErrorBoundary>,
    )

    expect(await screen.findByText('Recovered panel')).toBeInTheDocument()
    expect(Panel.isLoaded()).toBe(true)
    expect(importComponent).toHaveBeenCalledTimes(callsBeforeRetry + 1)
  } finally {
    consoleError.mockRestore()
  }
})

it('recovers on mount after a failed preload', async () => {
  const firstAttempt = createDeferred<{ default: ComponentType<object> }>()
  const importComponent = vi
    .fn<() => Promise<{ default: ComponentType<object> }>>()
    .mockReturnValueOnce(firstAttempt.promise)
    .mockResolvedValueOnce({ default: () => <p>Retried panel</p> })
  const Panel = preloadable(importComponent)

  Panel.preload()
  await act(async () => {
    firstAttempt.reject(new Error('Network blip'))
    await Promise.resolve()
  })
  expect(Panel.isLoaded()).toBe(false)

  render(
    <Suspense fallback="Loading">
      <Panel />
    </Suspense>,
  )

  expect(await screen.findByText('Retried panel')).toBeInTheDocument()
  expect(Panel.isLoaded()).toBe(true)
  expect(importComponent).toHaveBeenCalledTimes(2)
})
