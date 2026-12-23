import { waitFor } from '@testing-library/react'
import { renderRoutePage } from '@/test/route-page'
import ForgotPassword from '../page'

describe('legacy forgot-password route', () => {
  it.each([
    ['', '/reset-password'],
    [
      '?email=a%2Bb%40example.com&tag=x&tag=y',
      '/reset-password?email=a%2Bb%40example.com&tag=x&tag=y',
    ],
  ])('redirects %j to the reset-password flow with its query', async (query, destination) => {
    const route = renderRoutePage(ForgotPassword, {
      path: '/forgot-password',
      url: `/forgot-password${query}`,
    })

    await waitFor(() => expect(route.url()).toBe(destination))
  })
})
