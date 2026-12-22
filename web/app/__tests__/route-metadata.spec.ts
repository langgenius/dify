import { generateMetadata as generateInitMetadata } from '../(auth)/init/page'
import { generateMetadata as generateInstallMetadata } from '../(auth)/install/layout'
import { generateMetadata as generateCheckCodeMetadata } from '../(auth)/reset-password/check-code/layout'
import { generateMetadata as generateResetPasswordMetadata } from '../(auth)/reset-password/layout'
import { generateMetadata as generateSetPasswordMetadata } from '../(auth)/reset-password/set-password/layout'
import { generateMetadata as generateSignInCheckCodeMetadata } from '../(auth)/signin/check-code/layout'
import { generateMetadata as generateSignInMetadata } from '../(auth)/signin/page'
import { generateMetadata as generateSignupCheckCodeMetadata } from '../(auth)/signup/check-code/layout'
import { generateMetadata as generateSignupMetadata } from '../(auth)/signup/layout'
import { generateMetadata as generateSignupSetPasswordMetadata } from '../(auth)/signup/set-password/layout'
import { generateMetadata as generateAgentsMetadata } from '../(console)/agents/page'
import { generateMetadata as generateAppsMetadata } from '../(console)/apps/page'
import { generateMetadata as generateCollaborationDemoMetadata } from '../(console)/collaboration-demo/page'
import { generateMetadata as generateExternalAgentMonitoringMetadata } from '../(console)/external-agent/[agentId]/monitoring/page'
import { generateMetadata as generateExternalAgentOverviewMetadata } from '../(console)/external-agent/[agentId]/overview/page'
import { generateMetadata as generateHomeMetadata } from '../(console)/page'
import { generateMetadata as generatePublishedAppsMetadata } from '../(console)/published-apps/page'
import { generateMetadata as generateProviderConnectionsMetadata } from '../(end-user)/connections/[provider]/page'
import { generateMetadata as generateConnectionsMetadata } from '../(end-user)/connections/page'
import { generateMetadata as generateMyAccountMetadata } from '../(end-user)/my-account/page'
import { generateMetadata as generateMyAppsMetadata } from '../(end-user)/my-apps/page'
import { generateMetadata as generateWebappCheckCodeMetadata } from '../(webapp)/webapp-reset-password/check-code/layout'
import { generateMetadata as generateWebappResetPasswordMetadata } from '../(webapp)/webapp-reset-password/layout'
import { generateMetadata as generateWebappSetPasswordMetadata } from '../(webapp)/webapp-reset-password/set-password/layout'
import { generateMetadata as generateMigrateConversationsMetadata } from '../chat/[token]/migrate-conversations/page'
import { generateMetadata as generateCreateWorkspaceMetadata } from '../create-workspace/page'
import { generateMetadata as generateOAuthCallbackMetadata } from '../oauth-callback/layout'
import { generateMetadata as generateUnavailableMetadata } from '../webapp-unavailable/page'

vi.mock('@/i18n/server', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/i18n/server')>()),
  getLocaleOnServer: async () => 'en-US',
}))

vi.mock('@/service/console/server', () => ({ resolveServerConsoleApiUrl: () => null }))
vi.mock('../(auth)/signin/sign-in-page', () => ({ default: () => null }))
vi.mock('../(auth)/init/InitPasswordPopup', () => ({ default: () => null }))
vi.mock('@/app/components/apps', () => ({ Apps: () => null }))
vi.mock('@/features/agent-v2/roster/page', () => ({ default: () => null }))
vi.mock('@/features/home/page', () => ({ HomePage: () => null }))

describe('fixed route metadata', () => {
  it.each([
    [generateResetPasswordMetadata, 'Reset Password'],
    [generateCheckCodeMetadata, 'Check your email'],
    [generateSetPasswordMetadata, 'Set a password'],
    [generateWebappResetPasswordMetadata, 'Reset Password'],
    [generateWebappCheckCodeMetadata, 'Check your email'],
    [generateWebappSetPasswordMetadata, 'Set a password'],
    [generateSignupMetadata, 'Create your account'],
    [generateSignupCheckCodeMetadata, 'Check your email'],
    [generateSignupSetPasswordMetadata, 'Set a password'],
    [generateSignInCheckCodeMetadata, 'Check your email'],
    [generateInstallMetadata, 'Setting up an admin account'],
    [generateInitMetadata, 'Admin initialization password'],
    [generateOAuthCallbackMetadata, 'Sign in'],
    [generateAgentsMetadata, 'Agents'],
    [generateAppsMetadata, 'Studio'],
    [generateHomeMetadata, 'Home'],
    [generatePublishedAppsMetadata, 'Published apps'],
    [generateCollaborationDemoMetadata, 'Team collaboration demo'],
    [generateExternalAgentMonitoringMetadata, 'Monitoring'],
    [generateExternalAgentOverviewMetadata, 'Overview'],
    [generateConnectionsMetadata, 'My connections'],
    [generateMyAccountMetadata, 'My Account'],
    [generateMyAppsMetadata, 'My apps'],
    [generateMigrateConversationsMetadata, 'Earlier data'],
    [generateCreateWorkspaceMetadata, 'Create a workspace'],
  ])('provides the localized title %s', async (generateMetadata, expectedTitle) => {
    await expect(generateMetadata()).resolves.toMatchObject({ title: expectedTitle })
  })

  it('provides dynamic provider connection and unavailable document metadata', async () => {
    await expect(
      generateProviderConnectionsMetadata({ params: Promise.resolve({ provider: 'github' }) }),
    ).resolves.toMatchObject({ title: expect.stringContaining('github') })
    await expect(generateUnavailableMetadata()).resolves.toMatchObject({
      robots: { index: false },
    })
  })
})

describe('sign-in route metadata', () => {
  it.each([
    [undefined, 'Sign in'],
    ['next', 'One more step'],
    [['next', 'ignored'], 'One more step'],
  ])('uses the request-visible step %s', async (step, expectedTitle) => {
    await expect(
      generateSignInMetadata({ searchParams: Promise.resolve({ step }) }),
    ).resolves.toMatchObject({ title: expectedTitle })
  })
})
