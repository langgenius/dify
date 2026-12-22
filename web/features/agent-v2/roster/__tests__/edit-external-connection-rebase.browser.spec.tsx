import { page } from 'vite-plus/test/browser'
import { createExternalAgentDetail } from '@/test/console/external-agents'
import { apiError } from '@/test/fake-api'
import {
  comparison,
  createEditConnectionFixture,
  dialog,
  endpoint,
  expectComparisonRow,
  revision2,
  revision3,
  token,
  verify,
} from './edit-external-connection-fixture'
import { createExternalVerification } from './external-connection-fixture'

vi.unmock('react-i18next')

const { advanceConnection, requests, server, setup } = createEditConnectionFixture({
  date: '2026-11-20T10:20:00Z',
})

it('rebases an equal Verify conflict without a comparison and lets the user verify and save the latest revision', async () => {
  const provider = { organization: 'Same service', url: 'https://same.example.test' }
  server.detail = createExternalAgentDetail({
    connection: {
      ...server.detail.connection,
      card: {
        name: 'Same public agent',
        provider,
        skills: [],
        private_extension: 'old-private-value',
      },
      capabilities: { streaming: true, extensions: { first: true, second: false } },
    },
  })
  requests().verify.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  advanceConnection(revision2, 'New saver', {
    endpoint: 'https://my-change.example.test/agent',
    auth_type: 'bearer',
    has_credential: true,
    card: {
      skills: [],
      provider: { url: provider.url, organization: provider.organization },
      name: 'Same public agent',
      private_extension: 'new-private-value',
    },
    capabilities: { extensions: { second: false, first: true }, streaming: true },
  })
  await verify().click()
  await expect.poll(() => requests().detail.mock.calls.length).toBe(2)
  await expect.element(verify()).toBeEnabled()
  await expect.element(comparison()).not.toBeInTheDocument()
  await expect
    .element(dialog().getByText('This connection was updated by someone else.', { exact: true }))
    .not.toBeInTheDocument()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect.element(token()).toHaveValue('')
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).not.toHaveBeenCalled()
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify.mock.calls[1]![0].body).toEqual({
    endpoint: 'https://my-change.example.test/agent',
    auth_type: 'bearer',
    credential_action: 'keep',
    agent_id: server.detail.asset.id,
    expected_connection_revision_id: revision2,
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save).toHaveBeenCalledTimes(1)
  expect(requests().save.mock.calls[0]![0].body.expected_revision_id).toBe(revision2)
})

it('invalidates an equal Save conflict proof, retains the token and saves only after fresh verification', async () => {
  const originalProof = createExternalVerification()
  const refreshedProof = createExternalVerification({
    verification_id: '99999999-9999-4999-8999-999999999999',
  })
  requests().verify.mockResolvedValueOnce(originalProof).mockResolvedValueOnce(refreshedProof)
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('retained-save-token')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  advanceConnection(revision2, 'New saver', {
    endpoint: 'https://my-change.example.test/agent',
    auth_type: 'bearer',
    has_credential: true,
    interface_url: originalProof.interface_url,
    auth_check: originalProof.auth_check,
    card: originalProof.card,
    capabilities: originalProof.capabilities,
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(verify()).toBeEnabled()
  await expect.element(comparison()).not.toBeInTheDocument()
  await expect
    .element(dialog().getByText('This connection was updated by someone else.', { exact: true }))
    .not.toBeInTheDocument()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect.element(token()).toHaveValue('retained-save-token')
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).toHaveBeenCalledTimes(1)
  const originalSave = requests().save.mock.calls[0]![0].body
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify.mock.calls[1]![0].body).toEqual({
    endpoint: 'https://my-change.example.test/agent',
    auth_type: 'bearer',
    credential_action: 'replace',
    credential: 'retained-save-token',
    agent_id: server.detail.asset.id,
    expected_connection_revision_id: revision2,
  })
  expect(requests().save).toHaveBeenCalledTimes(1)
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save).toHaveBeenCalledTimes(2)
  expect(requests().save.mock.calls[1]![0].body).toEqual({
    verification_id: refreshedProof.verification_id,
    expected_revision_id: revision2,
    idempotency_key: expect.any(String),
  })
  expect(requests().save.mock.calls[1]![0].body.idempotency_key).not.toBe(
    originalSave.idempotency_key,
  )
})

it('blocks recovery after a failed latest read and unlocks manual verification when a retry finds equal public configuration', async () => {
  requests().verify.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('discard-after-read-failure')
  advanceConnection(revision2, 'Jamie Lee', {
    endpoint: 'https://my-change.example.test/agent',
    auth_type: 'bearer',
    has_credential: true,
  })
  requests().detail.mockRejectedValueOnce(apiError({ status: 404, message: 'Not found' }))
  await verify().click()
  await expect
    .element(
      dialog().getByText('Could not load the latest connection. Retry before continuing.', {
        exact: true,
      }),
    )
    .toBeVisible()
  await expect
    .element(dialog().getByRole('button', { name: 'Use latest configuration', exact: true }))
    .toBeDisabled()
  await expect
    .element(dialog().getByRole('button', { name: 'Keep my edits', exact: true }))
    .toBeDisabled()
  expect(requests().save).not.toHaveBeenCalled()
  await dialog().getByRole('button', { name: 'Retry', exact: true }).click()
  await expect.element(verify()).toBeEnabled()
  await expect.element(comparison()).not.toBeInTheDocument()
  await expect
    .element(dialog().getByRole('button', { name: 'Retry', exact: true }))
    .not.toBeInTheDocument()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect.element(token()).toHaveValue('')
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).not.toHaveBeenCalled()
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify.mock.calls[1]![0].body.expected_connection_revision_id).toBe(revision2)
  expect(requests().verify.mock.calls[1]![0].body.credential_action).toBe('keep')
  expect(requests().verify.mock.calls[1]![0].body).not.toHaveProperty('credential')
  expect(requests().save).not.toHaveBeenCalled()
})

it('compares the updated base after a second conflict without retaining the previous verification snapshot or saving automatically', async () => {
  const staleCard = { name: 'Previous verification snapshot' }
  const revision2Card = { name: 'Revision two service' }
  const revision3Card = { name: 'Revision three service' }
  requests().verify.mockResolvedValueOnce(
    createExternalVerification({
      interface_url: 'https://previous-verification.example.test/interface',
      card: staleCard,
      capabilities: { streaming: false },
    }),
  )
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  advanceConnection(revision2, 'Jamie Lee', {
    interface_url: 'https://revision-two.example.test/interface',
    profile: 'a2a_v2',
    card: revision2Card,
    capabilities: { streaming: true },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expectComparisonRow('Agent Card', staleCard, revision2Card)
  await expect
    .element(dialog().getByRole('button', { name: 'Keep my edits', exact: true }))
    .toBeEnabled()
  await dialog().getByRole('button', { name: 'Keep my edits', exact: true }).click()
  await token().fill('replacement-for-revision2')
  advanceConnection(revision3, 'Second saver', {
    interface_url: 'https://revision-three.example.test/interface',
    profile: 'a2a_v3',
    card: revision3Card,
    capabilities: { streaming: false, traceability_supported: true },
  })
  requests().verify.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await verify().click()
  await expectComparisonRow(
    'Interface URL',
    'https://revision-two.example.test/interface',
    'https://revision-three.example.test/interface',
  )
  await expectComparisonRow('Protocol profile', 'a2a_v2', 'a2a_v3')
  await expectComparisonRow('Agent Card', revision2Card, revision3Card)
  await expectComparisonRow(
    'Capabilities',
    { streaming: true },
    { streaming: false, traceability_supported: true },
  )
  await expect.element(comparison()).not.toMatchTextContent('Previous verification snapshot')
  await expect
    .element(dialog().getByText('Saved by Second saver 2 minutes ago', { exact: true }))
    .toBeVisible()
  await dialog().getByRole('button', { name: 'Keep my edits', exact: true }).click()
  await expect.element(token()).toHaveValue('')
  await token().fill('fresh-replacement-for-revision3')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify).toHaveBeenCalledTimes(3)
  expect(requests().verify.mock.calls[2]![0].body.expected_connection_revision_id).toBe(revision3)
  expect(requests().verify.mock.calls[2]![0].body.credential).toBe(
    'fresh-replacement-for-revision3',
  )
  expect(requests().save).toHaveBeenCalledTimes(1)
})

it('rebases a recovered Save conflict using the submitted credential comparison without retaining its token', async () => {
  server.detail = createExternalAgentDetail({
    connection: { ...server.detail.connection, auth_type: 'none', has_credential: false },
  })
  const proof = createExternalVerification()
  requests().verify.mockResolvedValue(proof)
  requests()
    .save.mockRejectedValueOnce(apiError({ status: 500, message: 'Internal server error' }))
    .mockRejectedValueOnce(apiError({ status: 409, code: 'conflict', message: 'Conflict' }))
  const { trigger } = await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await dialog().getByRole('combobox', { name: 'Authentication', exact: true }).click()
  await page.getByRole('option', { name: 'Bearer token', exact: true }).click()
  await token().fill('replacement-test-token')
  await verify().click()
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .element(dialog().getByRole('button', { name: 'Check save status', exact: true }))
    .toBeVisible()
  await dialog().getByRole('button', { name: 'Close', exact: true }).last().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  advanceConnection(revision2, 'New saver', {
    endpoint: 'https://my-change.example.test/agent',
    auth_type: 'bearer',
    has_credential: true,
    interface_url: proof.interface_url,
    auth_check: proof.auth_check,
    card: proof.card,
    capabilities: proof.capabilities,
  })
  await trigger.click()
  await expect.element(token()).toHaveValue('')
  await dialog().getByRole('button', { name: 'Check save status', exact: true }).click()
  await expect.element(verify()).toBeEnabled()
  await expect.element(comparison()).not.toBeInTheDocument()
  expect(requests().save.mock.calls[1]![0]).toEqual(requests().save.mock.calls[0]![0])
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify.mock.calls[1]![0].body).toMatchObject({
    auth_type: 'bearer',
    credential_action: 'keep',
    expected_connection_revision_id: revision2,
  })
  expect(requests().verify.mock.calls[1]![0].body).not.toHaveProperty('credential')
})
