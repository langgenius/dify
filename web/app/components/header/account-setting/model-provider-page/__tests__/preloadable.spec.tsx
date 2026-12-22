import { render, screen } from '@testing-library/react'
import { Suspense } from 'react'
import { preloadable } from '../preloadable'

const createPanel = () => preloadable(async () => ({ default: () => <p>Loaded panel</p> }))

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
