import { createMemoryRouter, Outlet, RouterProvider } from 'react-router'
import { expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import Link from '@/next/link'
import { NavigationProgress } from '../navigation-progress'

it('appears only after the delay and leaves when the next page is ready', async () => {
  let finishLoading = () => {}
  const pageCode = new Promise<void>((resolve) => {
    finishLoading = resolve
  })
  const router = createMemoryRouter([
    {
      element: (
        <>
          <Outlet />
          <NavigationProgress />
        </>
      ),
      children: [
        { path: '/', element: <Link href="/next">Open next page</Link> },
        {
          path: '/next',
          lazy: async () => {
            await pageCode
            return { Component: () => <h1>Next page</h1> }
          },
        },
      ],
    },
  ])
  const screen = await render(<RouterProvider router={router} />)
  const link = screen.getByRole('link', { name: 'Open next page' })
  const progress = screen.getByRole('progressbar', {
    name: 'common.loading',
    includeHidden: true,
  })
  await expect.element(link).toBeVisible()
  await expect.element(progress).not.toBeInTheDocument()

  await link.click()
  await expect.element(progress).toBeInTheDocument()

  // Drive the animation clock instead of racing the real delay.
  const animations = progress.element().getAnimations()
  for (const animation of animations) {
    animation.pause()
    animation.currentTime = 199
  }
  await expect.element(progress).not.toBeVisible()
  for (const animation of animations) animation.currentTime = 201
  await expect.element(progress).toBeVisible()
  await expect.element(link).toBeVisible()

  finishLoading()
  await expect.element(screen.getByRole('heading', { name: 'Next page' })).toBeVisible()
  await expect.element(progress).not.toBeInTheDocument()
})
