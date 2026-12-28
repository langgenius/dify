import type { ComponentType, ReactNode } from 'react'
import { act, render, screen } from '@testing-library/react'
import { Component, Suspense } from 'react'
import { preloadable } from '../preloadable'

type Module = { default: ComponentType<object> }

const panel = { default: () => <p>Loaded panel</p> }

class ErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean }> {
  override state = { hasError: false }

  static getDerivedStateFromError() {
    return { hasError: true }
  }

  override render() {
    return this.state.hasError ? 'Failed' : this.props.children
  }
}

const renderPanel = (Panel: ComponentType) =>
  render(
    <ErrorBoundary>
      <Suspense fallback="Loading">
        <Panel />
      </Suspense>
    </ErrorBoundary>,
  )

it('shows the fallback until a component that was not preloaded arrives', async () => {
  renderPanel(preloadable(async () => panel))
  expect(screen.getByText('Loading')).toBeInTheDocument()
  expect(await screen.findByText('Loaded panel')).toBeInTheDocument()
})

it('renders a preloaded component without showing the fallback', async () => {
  const Panel = preloadable(async () => panel)
  await act(async () => Panel.preload())
  renderPanel(Panel)
  expect(screen.queryByText('Loading')).not.toBeInTheDocument()
  expect(screen.getByText('Loaded panel')).toBeInTheDocument()
})

it('imports again on mount after a failed preload', async () => {
  const Panel = preloadable(
    vi
      .fn<() => Promise<Module>>()
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValue(panel),
  )
  await act(async () => Panel.preload())
  renderPanel(Panel)
  expect(await screen.findByText('Loaded panel')).toBeInTheDocument()
})

it('reports a failed import to the error boundary instead of retrying it', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  const importComponent = vi.fn<() => Promise<Module>>(async () => {
    // A failed request settles in a later task, after React has shown the fallback.
    await new Promise((resolve) => setTimeout(resolve, 0))
    throw new Error('offline')
  })
  renderPanel(preloadable(importComponent))
  expect(await screen.findByText('Failed')).toBeInTheDocument()
  expect(importComponent).toHaveBeenCalledTimes(1)
})
