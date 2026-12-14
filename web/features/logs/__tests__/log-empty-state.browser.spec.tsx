import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { LogEmptyState } from '../log-empty-state'

it('offers the published Web App even when the access methods link is unavailable', async () => {
  onTestFinished(guardUnexpectedFetch())
  const webAppUrl = 'https://app.example.com/chat/test-token'
  const screen = await render(<LogEmptyState kind="chat" webAppUrl={webAppUrl} />)

  const link = screen.getByRole('link')
  await expect.element(link).toHaveAccessibleName(/appLog\.table\.empty\.element\.openWebApp/)
  await expect.element(link).toHaveAttribute('href', webAppUrl)
})
