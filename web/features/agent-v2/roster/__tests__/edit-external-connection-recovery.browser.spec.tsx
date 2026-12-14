import { createExternalAgentDetail } from '@/test/console/external-agents'
import { apiError } from '@/test/fake-api'
import {
  createEditConnectionFixture,
  dialog,
  endpoint,
  token,
  verify,
} from './edit-external-connection-fixture'
import { createExternalVerification } from './external-connection-fixture'

vi.unmock('react-i18next')

const { requests, server, setup } = createEditConnectionFixture()

function freezeCurrentDate() {
  const now = Date.now()
  vi.setSystemTime(now)
  onTestFinished(() => {
    vi.useRealTimers()
  })
  return now
}

it('replaces conflicted edits with the latest configuration and requires another edit before verification', async () => {
  const now = freezeCurrentDate()
  server.detail = createExternalAgentDetail({
    connection: {
      ...server.detail.connection,
      saved_by: { id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', name: 'Initial saver' },
      saved_at: new Date(now - 86400000).toISOString(),
    },
  })
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await expect.element(endpoint()).toHaveAccessibleDescription('')
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('discarded-token')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  server.detail = createExternalAgentDetail({
    asset: {
      ...server.detail.asset,
      created_by: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      updated_at: new Date(now - 7200000).toISOString(),
    },
    connection: {
      ...server.detail.connection,
      revision_id: '88888888-8888-4888-8888-888888888888',
      endpoint: 'https://latest.example.test/agent',
      auth_type: 'none',
      has_credential: false,
      verified_at: new Date(now - 30000).toISOString(),
      saved_by: { id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', name: 'Earlier conflict saver' },
      saved_at: new Date(now - 600000).toISOString(),
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .element(dialog().getByText('This connection was updated by someone else.', { exact: true }))
    .toBeVisible()
  await expect.element(dialog().getByText('Your changes', { exact: true })).toBeVisible()
  await expect.element(dialog().getByText('Latest configuration', { exact: true })).toBeVisible()
  await expect
    .element(dialog().getByText('https://my-change.example.test/agent', { exact: true }))
    .toBeVisible()
  await expect
    .element(dialog().getByText('https://latest.example.test/agent', { exact: true }))
    .toBeVisible()
  const original = requests().save.mock.calls[0]![0]
  requests().verify.mockResolvedValue(
    createExternalVerification({ verification_id: '99999999-9999-4999-8999-999999999999' }),
  )
  server.detail = {
    ...server.detail,
    connection: {
      ...server.detail.connection,
      revision_id: '77777777-7777-4777-8777-777777777777',
      saved_by: { id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', name: ' Jamie Lee ' },
      saved_at: new Date(now - 300000).toISOString(),
    },
  }
  await dialog().getByRole('button', { name: 'Use latest configuration', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://latest.example.test/agent')
  await expect.element(endpoint()).toHaveAccessibleDescription('Saved by Jamie Lee 5 minutes ago')
  await expect.element(token()).not.toBeInTheDocument()
  await expect.element(verify()).toBeDisabled()
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).toHaveBeenCalledTimes(1)
  await endpoint().fill('https://another-change.example.test/agent')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://another-change.example.test/agent',
      auth_type: 'none',
      credential_action: 'remove',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: '77777777-7777-4777-8777-777777777777',
    },
  })
  expect(requests().save.mock.calls[1]![0].body).toEqual({
    verification_id: '99999999-9999-4999-8999-999999999999',
    expected_revision_id: '77777777-7777-4777-8777-777777777777',
    idempotency_key: expect.any(String),
  })
  expect(requests().save.mock.calls[1]![0].body.idempotency_key).not.toBe(
    original.body.idempotency_key,
  )
})

it('keeps the edited endpoint and authentication after a conflict but reverifies a fresh credential against the latest revision', async () => {
  const now = freezeCurrentDate()
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await expect.element(endpoint()).toHaveAccessibleDescription('')
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('discarded-token')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  server.detail = createExternalAgentDetail({
    asset: {
      ...server.detail.asset,
      created_by: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      updated_at: new Date(now - 7200000).toISOString(),
    },
    connection: {
      ...server.detail.connection,
      revision_id: '88888888-8888-4888-8888-888888888888',
      endpoint: 'https://latest.example.test/agent',
      auth_type: 'none',
      has_credential: false,
      verified_at: new Date(now - 30000).toISOString(),
      saved_by: { id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', name: ' Jamie Lee ' },
      saved_at: new Date(now - 300000).toISOString(),
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .element(
      dialog().getByText('Credentials are not shown. Enter a replacement again if needed.', {
        exact: true,
      }),
    )
    .toBeVisible()
  const original = requests().save.mock.calls[0]![0]
  await dialog().getByRole('button', { name: 'Keep my edits', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect
    .element(endpoint())
    .toHaveAccessibleDescription(
      'Latest configuration: https://latest.example.test/agent, by Jamie Lee',
    )
  await expect.element(token()).toHaveValue('')
  await expect.element(verify()).toBeVisible()
  expect(requests().verify).toHaveBeenCalledTimes(1)
  expect(requests().save).toHaveBeenCalledTimes(1)
  await token().fill('new-replacement-token')
  requests().verify.mockResolvedValue(
    createExternalVerification({ verification_id: '99999999-9999-4999-8999-999999999999' }),
  )
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://my-change.example.test/agent',
      auth_type: 'bearer',
      credential_action: 'replace',
      credential: 'new-replacement-token',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: '88888888-8888-4888-8888-888888888888',
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save.mock.calls[1]![0].body).toEqual({
    verification_id: '99999999-9999-4999-8999-999999999999',
    expected_revision_id: '88888888-8888-4888-8888-888888888888',
    idempotency_key: expect.any(String),
  })
  expect(requests().save.mock.calls[1]![0].body.idempotency_key).not.toBe(
    original.body.idempotency_key,
  )
})

it('uses the latest saved credential when keeping endpoint edits without replaying the discarded replacement', async () => {
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await token().fill('discarded-token')
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  server.detail = createExternalAgentDetail({
    connection: {
      ...server.detail.connection,
      revision_id: '88888888-8888-4888-8888-888888888888',
      endpoint: 'https://latest.example.test/agent',
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await dialog().getByRole('button', { name: 'Keep my edits', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect.element(token()).toHaveValue('')
  await expect.element(verify()).toBeEnabled()
  await verify().click()
  await expect
    .element(dialog().getByRole('button', { name: 'Save changes', exact: true }))
    .toBeEnabled()
  expect(requests().verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://my-change.example.test/agent',
      auth_type: 'bearer',
      credential_action: 'keep',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: '88888888-8888-4888-8888-888888888888',
    },
  })
  expect(requests().save).toHaveBeenCalledTimes(1)
})

it('identifies the latest saver by account ID when their name is unavailable', async () => {
  const now = freezeCurrentDate()
  requests().save.mockRejectedValueOnce(
    apiError({ status: 409, code: 'conflict', message: 'Conflict' }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  server.detail = createExternalAgentDetail({
    asset: {
      ...server.detail.asset,
      created_by: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      updated_at: new Date(now - 60000).toISOString(),
    },
    connection: {
      ...server.detail.connection,
      revision_id: '88888888-8888-4888-8888-888888888888',
      endpoint: 'https://latest.example.test/agent',
      verified_at: new Date(now - 120000).toISOString(),
      saved_by: { id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', name: null },
      saved_at: new Date(now - 300000).toISOString(),
    },
  })
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await dialog().getByRole('button', { name: 'Use latest configuration', exact: true }).click()
  await expect.element(endpoint()).toHaveValue('https://latest.example.test/agent')
  await expect
    .element(endpoint())
    .toHaveAccessibleDescription('Saved by eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee 5 minutes ago')
})

it('recovers an unknown connection Save with the original proof, revision and key after reopening', async () => {
  const proof = createExternalVerification()
  requests().verify.mockResolvedValue(proof)
  requests().save.mockRejectedValueOnce(apiError({ status: 500, message: 'Internal server error' }))
  const { trigger } = await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .element(dialog().getByRole('button', { name: 'Check save status', exact: true }))
    .toBeVisible()
  const original = requests().save.mock.calls[0]![0]
  await dialog().getByRole('button', { name: 'Close', exact: true }).last().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse(proof.expires_at) + 1)
  onTestFinished(() => clock.mockRestore())
  await trigger.click()
  await dialog().getByRole('button', { name: 'Check save status', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save).toHaveBeenCalledTimes(2)
  expect(requests().save.mock.calls[1]![0]).toEqual(original)
  expect(requests().verify).toHaveBeenCalledTimes(1)
})

it('discards an ordinary edit session and loads the latest saved connection on reopen', async () => {
  const { trigger } = await setup()
  await endpoint().fill('https://discarded.example.test/agent')
  await dialog().getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  server.detail = createExternalAgentDetail({
    connection: { ...server.detail.connection, endpoint: 'https://latest.example.test/agent' },
  })
  await trigger.click()
  await expect.element(endpoint()).toHaveValue('https://latest.example.test/agent')
  await expect.element(verify()).toBeDisabled()
  expect(requests().detail).toHaveBeenCalledTimes(2)
})

it('can discard an unresolved save and load the latest connection without replaying it', async () => {
  requests().save.mockRejectedValueOnce(apiError({ status: 500, message: 'Internal server error' }))
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .element(dialog().getByRole('button', { name: 'Check save status', exact: true }))
    .toBeVisible()

  server.detail = createExternalAgentDetail({
    connection: {
      ...server.detail.connection,
      endpoint: 'https://already-saved.example.test/agent',
    },
  })
  await dialog().getByRole('button', { name: 'Discard and start over', exact: true }).click()

  await expect.element(endpoint()).toHaveValue('https://already-saved.example.test/agent')
  await expect.element(verify()).toBeDisabled()
  expect(requests().save).toHaveBeenCalledOnce()
})
