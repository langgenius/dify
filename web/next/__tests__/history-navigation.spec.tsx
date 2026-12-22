import { act, render, screen, waitFor } from '@testing-library/react'
import { createBrowserRouter, Outlet, RouterProvider } from 'react-router'
import { usePathname, useSearchParams } from '../navigation'

function Location({ name }: { name: string }) {
  const pathname = usePathname()
  const search = useSearchParams().toString()
  return <main>{`${name} ${pathname}${search ? `?${search}` : ''}`}</main>
}

describe('location hooks during history navigation', () => {
  it('keeps the outgoing location until a pending back navigation commits', async () => {
    window.history.replaceState(null, '', '/first')
    let releaseFirst = () => {}
    const firstLoaded = new Promise<void>((resolve) => {
      releaseFirst = resolve
    })
    let delayFirst = false
    const router = createBrowserRouter([
      {
        Component: Outlet,
        children: [
          {
            path: '/first',
            loader: async () => {
              if (delayFirst) await firstLoaded
              return null
            },
            element: <Location name="first" />,
            HydrateFallback: () => null,
          },
          { path: '/second', element: <Location name="second" /> },
        ],
      },
    ])
    render(<RouterProvider router={router} />)
    await screen.findByText('first /first')

    await act(() => router.navigate('/second'))
    act(() => window.history.pushState(window.history.state, '', '/second?tab=logs'))
    expect(screen.getByRole('main')).toHaveTextContent('second /second?tab=logs')

    act(() => window.history.back())
    await waitFor(() => expect(window.location.search).toBe(''))
    expect(screen.getByRole('main')).toHaveTextContent('second /second')

    delayFirst = true
    act(() => window.history.back())
    await waitFor(() => expect(window.location.pathname).toBe('/first'))
    await waitFor(() => expect(router.state.navigation.state).toBe('loading'))
    expect(screen.getByRole('main')).toHaveTextContent('second /second')

    await act(async () => releaseFirst())
    await screen.findByText('first /first')
  })
})
