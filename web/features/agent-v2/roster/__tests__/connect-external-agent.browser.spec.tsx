import type { ExternalAgentVerificationResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import common from '@/i18n/locales/en-US/common.json'
import contacts from '@/i18n/locales/en-US/contacts.json'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import {
  ConnectExternalAgent,
  ConnectExternalAgentTrigger,
} from '../components/connect-external-agent'
import { createExternalOperation, createExternalVerification } from './external-connection-fixture'

function ConnectExternalAgentHarness() {
  const [handle] = useState(() => createDialogHandle())
  return (
    <>
      <ConnectExternalAgentTrigger handle={handle} />
      <ConnectExternalAgent handle={handle} />
    </>
  )
}

// boundary: observe events at the Amplitude integration.
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))

const workspace = {
  workspace_id: TEST_WORKSPACE_ID,
  workspace_plan: 'professional',
  mode: 'create',
}

const fake = setupFakeApi({
  console: {
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      verify: { post: () => createExternalVerification() },
      post: () => createExternalOperation(),
    },
  },
})
let navigation: ReturnType<typeof createTestNavigation>
const requests = {
  get capabilities() {
    return fake.console.externalAgents.capabilities.get
  },
  get verify() {
    return fake.console.externalAgents.verify.post
  },
  get create() {
    return fake.console.externalAgents.post
  },
  get push() {
    return navigation.router.push
  },
}
// boundary: restore real English translations for browser interactions.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

const dialog = () => page.getByRole('dialog', { name: 'Connect external agent', exact: true })
const endpoint = () => dialog().getByRole('textbox', { name: 'A2A endpoint', exact: true })
const verify = () => dialog().getByRole('button', { name: 'Verify connection', exact: true })
const role = () => dialog().getByRole('textbox', { name: /Role/ })
const description = () => dialog().getByRole('textbox', { name: 'Description', exact: true })

async function setup() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, common, contacts } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner', plan: 'professional' },
    accountProfile: { id: '11111111-1111-4111-8111-111111111111' },
  })
  onTestFinished(() => queryClient.clear())
  const { NavigationProvider } = navigation
  await render(
    <QueryProvider>
      <NavigationProvider>
        <I18nextProvider i18n={i18n}>
          <div className="p-8">
            <ConnectExternalAgentHarness />
          </div>
        </I18nextProvider>
      </NavigationProvider>
    </QueryProvider>,
  )
  const trigger = page.getByRole('button', { name: 'Connect external agent', exact: true })
  await expect.element(trigger).toBeEnabled()
  await trigger.click()
  await expect.element(dialog()).toBeVisible()
  return { trigger }
}

it('opens the connection guide from the endpoint help', async () => {
  await setup()
  const topic = dialog().getByRole('button', { name: 'A2A endpoint', exact: true })
  await topic.click()
  const help = page.getByRole('dialog', { name: 'A2A endpoint', exact: true })
  await expect.element(help).toMatchTextContent(agentRoster['external.connection.endpointHint'])
  await expect
    .element(help.getByRole('link', { name: /^Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/build/new-agent/external-agents#connect',
    )
})

async function reachDetails() {
  await endpoint().fill('https://agents.example.test/contract')
  await verify().click()
  await expect.element(description()).toHaveValue('Reviews contracts.')
}

beforeEach(() => {
  vi.mocked(trackEvent).mockClear()
  navigation = createTestNavigation()
  requests.capabilities.mockReset().mockResolvedValue(createExternalAgentCapabilities())
  requests.verify.mockReset().mockResolvedValue(createExternalVerification())
  requests.create.mockReset().mockResolvedValue(createExternalOperation())
  requests.push.mockReset()
})

it('verifies None/remove, preserves metadata across Back, and navigates only after a committed Create receipt', async () => {
  await setup()
  await reachDetails()
  expect(requests.verify).toHaveBeenCalledExactlyOnceWith({
    body: {
      endpoint: 'https://agents.example.test/contract',
      auth_type: 'none',
      credential_action: 'remove',
    },
  })
  await expect
    .element(
      dialog().getByText('Connection verified. Authentication was not exercised.', { exact: true }),
    )
    .toBeVisible()
  expect(requests.create).not.toHaveBeenCalled()
  await role().fill('Legal operations')
  await description().fill('Custom description')
  await dialog().getByRole('button', { name: 'Back', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://agents.example.test/contract')
  await dialog().getByRole('button', { name: 'Continue', exact: true }).click()
  await expect.element(role()).toHaveValue('Legal operations')
  await expect.element(description()).toHaveValue('Custom description')
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await expect
    .poll(() => requests.push.mock.calls)
    .toEqual([[`/external-agent/${createExternalOperation().resource_id}/overview`]])
  expect(requests.create).toHaveBeenCalledExactlyOnceWith({
    body: {
      verification_id: createExternalVerification().verification_id,
      metadata: {
        name: 'Contract Review Agent',
        role: 'Legal operations',
        description: 'Custom description',
      },
      idempotency_key: expect.any(String),
    },
  })
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(vi.mocked(trackEvent).mock.calls).toEqual([
    ['external_agent_connect', { ...workspace, action: 'opened' }],
    ['external_agent_connect', { ...workspace, action: 'verify_succeeded' }],
    [
      'external_agent_connect',
      {
        ...workspace,
        action: 'saved',
        external_agent_id: createExternalOperation().resource_id,
      },
    ],
  ])
})

it('validates native endpoint/token fields and invalidates verification when connection inputs change', async () => {
  requests.verify.mockResolvedValueOnce(createExternalVerification()).mockResolvedValueOnce(
    createExternalVerification({
      verification_id: '77777777-7777-4777-8777-777777777777',
      auth_check: 'passed_for_read_endpoint',
    }),
  )
  await setup()
  await endpoint().fill('ftp://agents.example.test')
  await verify().click()
  await expect.element(endpoint()).toBeInvalid()
  expect(requests.verify).not.toHaveBeenCalled()
  await endpoint().fill('https://agents.example.test/contract')
  await dialog().getByRole('combobox', { name: 'Authentication', exact: true }).click()
  await page.getByRole('option', { name: 'Bearer token', exact: true }).click()
  const token = () => dialog().getByLabelText('Token', { exact: true })
  await token().fill('has whitespace')
  await verify().click()
  await expect.element(token()).toBeInvalid()
  expect(requests.verify).not.toHaveBeenCalled()
  await token().fill('first-token')
  await verify().click()
  await expect.element(description()).toBeVisible()
  await role().fill('Discard after changed connection')
  await dialog().getByRole('button', { name: 'Back', exact: true }).click()
  await expect.element(token()).toHaveValue('')
  await endpoint().fill('https://another.example.test/agent')
  await expect
    .element(dialog().getByRole('button', { name: 'Continue', exact: true }))
    .not.toBeInTheDocument()
  await token().fill('second-token')
  await verify().click()
  await expect.element(role()).toHaveValue('')
  await expect
    .element(dialog().getByText('Authentication passed for a read-only endpoint.', { exact: true }))
    .toBeVisible()
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => requests.create.mock.calls).toHaveLength(1)
  expect(requests.verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://another.example.test/agent',
      auth_type: 'bearer',
      credential_action: 'replace',
      credential: 'second-token',
    },
  })
  expect(requests.create.mock.calls[0]![0].body.verification_id).toBe(
    '77777777-7777-4777-8777-777777777777',
  )
})

it('keeps Save visually primary and blocks repeated submission while creation is pending', async () => {
  const creation = hold(requests.create)
  await setup()
  await reachDetails()
  const save = dialog().getByRole('button', { name: 'Save', exact: true })
  await expect.element(save).toBeEnabled()
  const appearance = () => {
    const style = getComputedStyle(save.element())
    return { background: style.backgroundColor, foreground: style.color }
  }
  const primaryAppearance = appearance()
  await save.click()
  await creation.arrived
  await expect.element(save).toHaveAttribute('aria-disabled', 'true')
  await expect.element(save).toHaveFocus()
  // DIFY-3065: pending creation must retain the primary fill and label contrast.
  expect(appearance()).toEqual(primaryAppearance)
  await userEvent.keyboard('{Enter}')
  expect(requests.push).not.toHaveBeenCalled()
  creation.release()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests.create).toHaveBeenCalledOnce()
  expect(requests.push).toHaveBeenCalledExactlyOnceWith(
    `/external-agent/${createExternalOperation().resource_id}/overview`,
  )
})

it('locks a pending verification and displays a generic HTTP400 without inventing a failure category', async () => {
  const pending = createDeferred<ExternalAgentVerificationResponse>()
  requests.verify.mockImplementationOnce(() => pending.promise)
  await setup()
  await endpoint().fill('https://agents.example.test/contract')
  await verify().click()
  await expect.element(endpoint()).toBeDisabled()
  await expect.element(dialog().getByRole('button', { name: 'Close', exact: true })).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog()).toBeVisible()
  pending.reject(
    apiError({ code: 'bad_request', status: 400, message: 'Could not verify this connection.' }),
  )
  await expect
    .element(dialog().getByRole('alert'))
    .toMatchTextContent('Could not verify the connection.')
  await expect
    .element(dialog().getByRole('alert'))
    .toHaveTextContent('Could not verify the connection.')
  await expect.element(endpoint()).toHaveValue('https://agents.example.test/contract')
  await expect
    .element(dialog().getByText('skills[0].description is required.', { exact: true }))
    .not.toBeInTheDocument()
  expect(requests.create).not.toHaveBeenCalled()
  await verify().click()
  await expect.element(description()).toBeVisible()
  expect(vi.mocked(trackEvent).mock.calls).toEqual([
    ['external_agent_connect', { ...workspace, action: 'opened' }],
    ['external_agent_connect', { ...workspace, action: 'verify_failed' }],
    ['external_agent_connect', { ...workspace, action: 'verify_succeeded' }],
  ])
})

it('rejects expired verification before any Create request', async () => {
  const proof = createExternalVerification()
  requests.verify.mockResolvedValue(proof)
  await setup()
  await reachDetails()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse(proof.expires_at) + 1)
  onTestFinished(() => clock.mockRestore())
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await expect
    .element(dialog().getByRole('alert'))
    .toMatchTextContent('Verification expired. Verify the connection again.')
  expect(requests.create).not.toHaveBeenCalled()
  await dialog().getByRole('button', { name: 'Back', exact: true }).click()
  await expect.element(verify()).toBeVisible()
})

it('validates the prefilled and edited name before saving, and keeps verified evidence after an unrelated 400', async () => {
  const proof = createExternalVerification()
  requests.verify.mockResolvedValue({ ...proof, card: { ...proof.card, name: 'X'.repeat(256) } })
  requests.create.mockRejectedValueOnce(
    apiError({
      code: 'invalid_external_agent_configuration',
      status: 400,
      message: 'Invalid metadata',
    }),
  )
  await setup()
  await reachDetails()
  const name = dialog().getByRole('textbox', { name: 'Name', exact: true })
  const save = dialog().getByRole('button', { name: 'Save', exact: true })
  await save.click()
  await expect.element(dialog().getByText('Name must be 255 characters or less.')).toBeVisible()
  await name.fill('   ')
  await save.click()
  await expect.element(dialog().getByText('Name is required.')).toBeVisible()
  expect(requests.create).not.toHaveBeenCalled()

  await name.fill('  Valid name  ')
  await save.click()
  await expect.element(dialog().getByRole('alert')).toBeVisible()
  await name.fill('Corrected name')
  await save.click()
  await expect.poll(() => requests.push.mock.calls).toHaveLength(1)
  expect(requests.create.mock.calls[0]![0].body.metadata?.name).toBe('Valid name')
  expect(requests.verify).toHaveBeenCalledOnce()
})

it('recovers an unknown Create result with exactly the same body/key even after evidence expires', async () => {
  const proof = createExternalVerification()
  requests.verify.mockResolvedValue(proof)
  requests.create.mockRejectedValueOnce(
    apiError({ code: 'INTERNAL_SERVER_ERROR', status: 500, message: '' }),
  )
  const { trigger } = await setup()
  await reachDetails()
  await role().fill('Recovery role')
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await expect
    .element(dialog().getByRole('button', { name: 'Check save status', exact: true }))
    .toBeVisible()
  const original = requests.create.mock.calls[0]![0]
  await expect.element(role()).toBeDisabled()
  await dialog().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse(proof.expires_at) + 1)
  onTestFinished(() => clock.mockRestore())
  await trigger.click()
  await dialog().getByRole('button', { name: 'Check save status', exact: true }).click()
  await expect.poll(() => requests.push.mock.calls).toHaveLength(1)
  expect(requests.create).toHaveBeenCalledTimes(2)
  expect(requests.create.mock.calls[1]![0]).toEqual(original)
  expect(requests.verify).toHaveBeenCalledTimes(1)
})

it('starts a fresh connection session after closing an ordinary draft', async () => {
  const { trigger } = await setup()
  await reachDetails()
  await role().fill('Discarded role')
  await dialog().getByRole('button', { name: 'Back', exact: true }).click()
  await endpoint().fill('https://another.example.test/agent')
  await expect.element(verify()).toBeEnabled()
  await dialog().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await trigger.click()
  await expect.element(endpoint()).toHaveValue('')
  await expect.element(role()).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests.verify).toHaveBeenCalledTimes(1)
  expect(requests.create).not.toHaveBeenCalled()
  expect(vi.mocked(trackEvent).mock.calls).toEqual([
    ['external_agent_connect', { ...workspace, action: 'opened' }],
    ['external_agent_connect', { ...workspace, action: 'verify_succeeded' }],
    ['external_agent_connect', { ...workspace, action: 'abandoned', has_verified: true }],
    ['external_agent_connect', { ...workspace, action: 'opened' }],
    ['external_agent_connect', { ...workspace, action: 'abandoned', has_verified: false }],
  ])
})

it('discards an unknown Create result without retrying the request or reusing its proof', async () => {
  requests.create.mockRejectedValueOnce(
    apiError({ code: 'INTERNAL_SERVER_ERROR', status: 500, message: '' }),
  )
  await setup()
  await reachDetails()
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await dialog().getByRole('button', { name: 'Discard and start over', exact: true }).click()
  await expect.element(verify()).toBeEnabled()
  expect(requests.create).toHaveBeenCalledTimes(1)
  await verify().click()
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => requests.create.mock.calls).toHaveLength(2)
  expect(requests.verify).toHaveBeenCalledTimes(2)
  expect(requests.create.mock.calls[0]![0].body.idempotency_key).not.toBe(
    requests.create.mock.calls[1]![0].body.idempotency_key,
  )
})

it('restores the submitted details and connection settings after a recovered Create is definitively rejected', async () => {
  requests.create
    .mockRejectedValueOnce(apiError({ code: 'INTERNAL_SERVER_ERROR', status: 500, message: '' }))
    .mockRejectedValueOnce(apiError({ code: 'BAD_REQUEST', status: 400, message: '' }))
  const { trigger } = await setup()
  await endpoint().fill('https://agents.example.test/contract')
  await dialog().getByRole('combobox', { name: 'Authentication', exact: true }).click()
  await page.getByRole('option', { name: 'Bearer token', exact: true }).click()
  await dialog().getByLabelText('Token', { exact: true }).fill('session-test-token')
  await verify().click()
  await expect.element(role()).toBeVisible()
  await role().fill('Submitted role')
  await dialog().getByRole('button', { name: 'Save', exact: true }).click()
  await expect
    .element(dialog().getByRole('button', { name: 'Check save status', exact: true }))
    .toBeVisible()
  await dialog().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await trigger.click()
  await expect.element(role()).toHaveValue('Submitted role')
  await dialog().getByRole('button', { name: 'Check save status', exact: true }).click()
  await expect.element(dialog().getByRole('button', { name: 'Back', exact: true })).toBeEnabled()
  expect(requests.create.mock.calls[1]![0]).toEqual(requests.create.mock.calls[0]![0])
  await dialog().getByRole('button', { name: 'Back', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://agents.example.test/contract')
  await expect
    .element(dialog().getByRole('combobox', { name: 'Authentication', exact: true }))
    .toHaveTextContent('Bearer token')
  await expect.element(dialog().getByLabelText('Token', { exact: true })).toHaveValue('')
})
