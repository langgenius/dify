import {
  clearOAuthRegistrationSignal,
  readOAuthRegistrationSignal,
} from '../components/base/amplitude/registration-session-state'
import { createAppRouter } from '../routes/router'

const createBrowserRouter = vi.hoisted(() => vi.fn((): string => window.location.search))
// boundary: the real router would start loading the landing page.
vi.mock('react-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router')>()),
  createBrowserRouter,
}))

it('takes the new-account marker out of the landing URL before it creates the router', () => {
  window.history.replaceState(null, '', '/apps?oauth_new_user=true&tab=all')
  onTestFinished(() => {
    clearOAuthRegistrationSignal()
    window.history.replaceState(null, '', '/')
  })

  createAppRouter()

  expect(createBrowserRouter).toHaveReturnedWith('?tab=all')
  expect(readOAuthRegistrationSignal()).toBe('?tab=all')
})
