import { createExternalAgentDetail } from '@/test/console/external-agents'
import { apiError } from '@/test/fake-api'
import {
  comparison,
  createEditConnectionFixture,
  dialog,
  endpoint,
  expectComparisonRow,
  revision2,
  token,
  verify,
} from './edit-external-connection-fixture'
import { createExternalVerification } from './external-connection-fixture'

vi.unmock('react-i18next')

const { advanceConnection, requests, server, setup } = createEditConnectionFixture({
  date: '2026-11-20T10:20:00Z',
})

it('shows only changed public properties and omits equal endpoint, authentication and credential values', async () => {
  const originalCard = {
    name: 'Original public agent',
    description: 'Original service details.',
    provider: { organization: 'Original provider' },
    version: '1.0.0',
    documentationUrl: 'https://original.example.test/docs',
    skills: [{ id: 'review', name: 'Contract review', description: 'Review contracts.' }],
    defaultInputModes: ['text/plain'],
    defaultOutputModes: ['application/json'],
    supportedInterfaces: [{ protocolVersion: '1.0', transport: 'HTTP+JSON' }],
    capabilities: { streaming: false },
    iconUrl: 'https://original.example.test/icon.png',
  }
  const latestCard = {
    ...originalCard,
    name: 'Latest public agent',
    provider: { organization: 'Latest provider' },
    version: '2.0.0',
    skills: [{ id: 'rewrite', name: 'Clause rewrite', description: 'Rewrite risky clauses.' }],
  }
  server.detail = createExternalAgentDetail({
    connection: {
      ...server.detail.connection,
      card: { ...originalCard, private_extension: { secret: 'original-private-card-value' } },
    },
  })
  requests().verify.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await token().fill('same-settings-replacement-secret')
  advanceConnection(revision2, 'Jamie Lee', {
    endpoint: server.detail.connection.endpoint,
    auth_type: 'bearer',
    has_credential: true,
    interface_url: 'https://latest.example.test/interface',
    profile: 'a2a_v2',
    auth_check: 'passed_for_read_endpoint',
    card: { ...latestCard, private_extension: { secret: 'latest-private-card-value' } },
    capabilities: { streaming: true, traceability_supported: false },
  })
  await verify().click()
  await expectComparisonRow(
    'Interface URL',
    'https://agents.example.test/contract',
    'https://latest.example.test/interface',
  )
  await expectComparisonRow('Protocol profile', 'a2a_v1', 'a2a_v2')
  await expectComparisonRow('Authentication verification', 'verified', 'passed_for_read_endpoint')
  await expectComparisonRow('Agent Card', originalCard, latestCard)
  await expectComparisonRow(
    'Capabilities',
    { traceability_supported: true },
    { streaming: true, traceability_supported: false },
  )
  expect(comparison().getByRole('rowheader').elements()).toHaveLength(5)
  for (const label of ['A2A endpoint', 'Authentication', 'Credential configured']) {
    await expect
      .element(comparison().getByRole('rowheader', { name: label, exact: true }))
      .not.toBeInTheDocument()
  }
  await expect
    .element(comparison())
    .not.toMatchTextContent(/private-card-value|same-settings-replacement-secret/)
  await expect
    .element(
      dialog().getByText(
        'Service details reflect the connection loaded when editing started, or your last successful verification.',
        { exact: true },
      ),
    )
    .toBeVisible()
  expect(requests().save).not.toHaveBeenCalled()
})

it('compares the last successful verification with the latest saved service details without exposing credentials or proof', async () => {
  const verifiedCard = {
    name: 'Successfully verified agent',
    description: 'Details returned by the last successful verification.',
    provider: { organization: 'Verified provider' },
    skills: [],
  }
  const latestCard = {
    name: 'Newer saved agent',
    description: 'Latest saved service details.',
    skills: [],
  }
  const proof = createExternalVerification({
    interface_url: 'https://verified.example.test/interface',
    auth_check: 'passed_for_read_endpoint',
    card: {
      ...verifiedCard,
      credential_ciphertext: 'private-encrypted-credential',
      private_extension: { token: 'private-card-token' },
    },
    capabilities: { streaming: false, traceability_supported: true },
  })
  requests().verify.mockResolvedValueOnce(proof)
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('private-replacement-credential')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  advanceConnection(revision2, 'Jamie Lee', {
    interface_url: 'https://latest.example.test/interface',
    profile: 'a2a_v2',
    auth_check: 'not_exercised',
    card: { ...latestCard, credential_ciphertext: 'latest-encrypted-credential' },
    capabilities: { streaming: true, traceability_supported: false },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expectComparisonRow(
    'A2A endpoint',
    'https://my-change.example.test/agent',
    'https://latest.example.test/agent',
  )
  await expectComparisonRow('Authentication', 'Bearer token', 'None')
  await expectComparisonRow('Credential configured', 'true', 'false')
  await expectComparisonRow(
    'Interface URL',
    proof.interface_url,
    'https://latest.example.test/interface',
  )
  await expectComparisonRow('Protocol profile', 'a2a_v1', 'a2a_v2')
  await expectComparisonRow('Authentication verification', proof.auth_check, 'not_exercised')
  await expectComparisonRow('Agent Card', verifiedCard, latestCard)
  await expectComparisonRow('Capabilities', proof.capabilities, {
    streaming: true,
    traceability_supported: false,
  })
  await expect
    .element(comparison())
    .not.toMatchTextContent(
      /private-replacement-credential|private-card-token|encrypted-credential|credential_ciphertext|private_extension/,
    )
  await expect.element(comparison()).not.toMatchTextContent(proof.verification_id)
  await expect.element(comparison()).not.toMatchTextContent(proof.expires_at)
  await expect.element(token()).toHaveValue('')
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).toHaveBeenCalledTimes(1)
})

async function triggerVerifyConflictBanner({
  verifyMessage,
  saverName,
  expectedSaverLabel,
}: {
  verifyMessage: string
  saverName: string | null
  expectedSaverLabel: string
}) {
  requests().verify.mockRejectedValueOnce(
    apiError({
      status: 409,
      code: 'conflict',
      message: verifyMessage,
    }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('discarded-token')
  advanceConnection(revision2, saverName)
  await verify().click()
  await expect
    .element(dialog().getByText('This connection was updated by someone else.', { exact: true }))
    .toBeVisible()
  await expect.element(dialog().getByText('Your changes', { exact: true })).toBeVisible()
  await expect
    .element(dialog().getByText('https://latest.example.test/agent', { exact: true }))
    .toBeVisible()
  await expect
    .element(dialog().getByText(`Saved by ${expectedSaverLabel} 2 minutes ago`, { exact: true }))
    .toBeVisible()
  expect(requests().save).not.toHaveBeenCalled()
}

it('recovers a Verify conflict through Use latest configuration and displays the revision saver audit', async () => {
  await triggerVerifyConflictBanner({
    verifyMessage: 'The connection changed; load its current configuration.',
    saverName: 'Jamie Lee',
    expectedSaverLabel: 'Jamie Lee',
  })
  await dialog().getByRole('button', { name: 'Use latest configuration', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://latest.example.test/agent')
  await expect.element(endpoint()).toHaveAccessibleDescription('Saved by Jamie Lee 2 minutes ago')
  await expect.element(token()).not.toBeInTheDocument()
  await expect.element(verify()).toBeDisabled()
  await endpoint().fill('https://my-fresh-edit.example.test/agent')
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).not.toHaveBeenCalled()
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://my-fresh-edit.example.test/agent',
      auth_type: 'none',
      credential_action: 'remove',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: revision2,
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save).toHaveBeenCalledTimes(1)
  expect(requests().save.mock.calls[0]![0].body.expected_revision_id).toBe(revision2)
})

it('recovers a Verify conflict through Keep my edits and displays the revision saver audit', async () => {
  await triggerVerifyConflictBanner({
    verifyMessage: 'Conflict',
    saverName: null,
    expectedSaverLabel: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  })
  await dialog().getByRole('button', { name: 'Keep my edits', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect
    .element(endpoint())
    .toHaveAccessibleDescription(
      'Latest configuration: https://latest.example.test/agent, by aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    )
  await expect.element(token()).toHaveValue('')
  await token().fill('fresh-replacement-token')
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).not.toHaveBeenCalled()
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://my-change.example.test/agent',
      auth_type: 'bearer',
      credential_action: 'replace',
      credential: 'fresh-replacement-token',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: revision2,
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save).toHaveBeenCalledTimes(1)
  expect(requests().save.mock.calls[0]![0].body.expected_revision_id).toBe(revision2)
})
