import { act, render, screen, waitFor } from '@testing-library/react'
import { useEffect } from 'react'
import { createMemoryRouter, Outlet, RouterProvider } from 'react-router'
import { RouteAnnouncer } from '../routes/announcer'

function Page({ title }: { title: string }) {
  useEffect(() => {
    document.title = title
  }, [title])
  return <h1>{title}</h1>
}

it('announces the title of each page a navigation opens, but not of the first', async () => {
  const router = createMemoryRouter([
    {
      element: (
        <>
          <RouteAnnouncer />
          <Outlet />
        </>
      ),
      children: [
        { path: '/', element: <Page title="Studio" /> },
        { path: '/datasets', element: <Page title="Knowledge" /> },
      ],
    },
  ])
  const { container } = render(<RouterProvider router={router} />)
  const announcer = container.querySelector('[aria-live]')
  expect(await screen.findByRole('heading', { name: 'Studio' })).toBeInTheDocument()
  expect(announcer).toBeEmptyDOMElement()

  await act(() => router.navigate('/datasets'))
  await waitFor(() => expect(announcer).toHaveTextContent('Knowledge'))

  act(() => {
    document.title = 'Knowledge · Handbook'
  })
  await waitFor(() => expect(announcer).toHaveTextContent('Knowledge · Handbook'))

  await act(() => router.navigate('/'))
  await waitFor(() => expect(announcer).toHaveTextContent('Studio'))
})
