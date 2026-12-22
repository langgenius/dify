import { page, userEvent } from 'vite-plus/test/browser'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { apiError, hold } from '@/test/fake-api'
import {
  createExternalOperation,
  createExternalVerification,
} from '../../../roster/__tests__/external-connection-fixture'
import { createOverviewPageFixture } from './page-fixture'

vi.unmock('react-i18next')

const { requests, server, setup } = createOverviewPageFixture()

async function checkForAgentCardUpdates() {
  const refresh = page.getByRole('button', { name: 'Check for updates', exact: true })
  await refresh.click()
  return refresh
}

function notification(name: string) {
  return page.getByRole('region', { name: 'Notifications' }).getByRole('dialog', { name })
}

it('refreshes the visible skills using the saved Bearer connection', async () => {
  const { verify, saveConnection } = requests()
  const { endpoint, revision_id: revisionId } = server.detail.connection
  const agentId = server.detail.asset.id
  const proof = createExternalVerification({
    warnings: { technical: [], business: ['skills_changed'] },
  })
  const result = hold(verify)
  const saving = hold(saveConnection)
  const { unmountSession } = await setup()

  await page.getByRole('button', { name: 'Manage agent', exact: true }).click()
  const menu = page.getByRole('menu')
  await expect.element(menu).toBeVisible()
  await expect
    .element(menu.getByRole('menuitem', { name: 'Check for updates', exact: true }))
    .not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(menu).not.toBeInTheDocument()
  const refresh = await checkForAgentCardUpdates()

  await expect.element(refresh).toBeDisabled()
  expect(await result.arrived).toEqual({
    body: {
      endpoint,
      auth_type: 'bearer',
      credential_action: 'keep',
      agent_id: agentId,
      expected_connection_revision_id: revisionId,
    },
  })
  expect(saveConnection).not.toHaveBeenCalled()
  result.resolve(proof)

  expect(await saving.arrived).toEqual({
    params: { agent_id: agentId },
    body: {
      verification_id: proof.verification_id,
      expected_revision_id: revisionId,
      idempotency_key: expect.any(String),
    },
  })
  await expect.element(refresh).toBeDisabled()

  const updatedRevisionId = '77777777-7777-4777-8777-777777777777'
  server.detail = {
    ...server.detail,
    asset: { ...server.detail.asset, active_connection_revision_id: updatedRevisionId },
    connection: {
      ...server.detail.connection,
      revision_id: updatedRevisionId,
      card: {
        ...server.detail.connection.card,
        skills: [{ id: 'renewal-review', name: 'Renewal review' }],
      },
    },
  }
  saving.release()

  const updated = notification('Agent Card updated.')
  await expect.element(updated.getByText('Agent skills have changed.')).toBeVisible()
  await expect.element(page.getByRole('heading', { name: 'Renewal review' })).toBeVisible()
  await expect
    .element(page.getByRole('heading', { name: 'Contract review' }))
    .not.toBeInTheDocument()
  await expect.element(refresh).toBeEnabled()
  await unmountSession()
})

it('saves a card with only an identity change and shows a title without change details', async () => {
  const proof = createExternalVerification({
    warnings: { business: ['agent_info_changed'], technical: [] },
  })
  requests().verify.mockResolvedValueOnce(proof)
  const { unmountSession } = await setup()

  await checkForAgentCardUpdates()
  await expect.element(notification('Agent Card updated.')).toHaveTextContent('Agent Card updated.')
  expect(requests().saveConnection).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: server.detail.asset.id },
    body: {
      verification_id: proof.verification_id,
      expected_revision_id: server.detail.connection.revision_id,
      idempotency_key: expect.any(String),
    },
  })
  await unmountSession()
})

it('reports an up-to-date card from the save result for a connection without authentication', async () => {
  server.detail.connection = {
    ...server.detail.connection,
    auth_type: 'none',
    has_credential: false,
  }
  requests().saveConnection.mockResolvedValueOnce(
    createExternalOperation({ kind: 'update_connection', result: { changed: false } }),
  )
  const { unmountSession } = await setup()

  await checkForAgentCardUpdates()
  await expect.element(notification('Agent Card is already up to date.')).toBeVisible()
  expect(requests().verify).toHaveBeenCalledExactlyOnceWith({
    body: {
      endpoint: server.detail.connection.endpoint,
      auth_type: 'none',
      credential_action: 'remove',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: server.detail.connection.revision_id,
    },
  })
  expect(requests().saveConnection).toHaveBeenCalledOnce()
  await unmountSession()
})

it('shows the actionable verification failure without saving the connection', async () => {
  requests().verify.mockRejectedValueOnce(
    apiError({
      code: 'verification_failed',
      status: 400,
      message: 'Could not verify the connection.',
      details: {
        details: { reason: 'authentication_failed', subreason: 'token_invalid_or_expired' },
      },
    }),
  )
  const { unmountSession } = await setup()

  const refresh = await checkForAgentCardUpdates()
  await expect.element(notification('The Bearer token is invalid or has expired.')).toBeVisible()
  await expect.element(refresh).toBeEnabled()
  expect(requests().saveConnection).not.toHaveBeenCalled()
  await unmountSession()
})

it('shows both Agent Card field diagnostics in the failure toast without saving', async () => {
  requests().verify.mockRejectedValueOnce(
    apiError({
      code: 'verification_failed',
      status: 400,
      message: 'Could not verify the connection.',
      details: {
        details: {
          reason: 'invalid_agent_card',
          subreason: 'agent_card_field_invalid',
          card_errors: [
            { path: 'skills[0].description', code: 'missing' },
            { path: 'supportedInterfaces[0].url', code: 'invalid' },
          ],
        },
      },
    }),
  )
  const { unmountSession } = await setup()

  const refresh = await checkForAgentCardUpdates()
  const notifications = page.getByRole('region', { name: 'Notifications' })
  const failure = notifications.getByRole('dialog', {
    name: 'Could not verify the Agent Card.',
    exact: true,
  })
  await expect.element(failure).toBeVisible()
  await expect
    .element(failure.getByText('skills[0].description is required.', { exact: true }))
    .toBeVisible()
  await expect
    .element(failure.getByText('supportedInterfaces[0].url is invalid.', { exact: true }))
    .toBeVisible()
  await expect.element(refresh).toBeEnabled()
  expect(notifications.getByRole('dialog').all()).toHaveLength(1)
  expect(requests().saveConnection).not.toHaveBeenCalled()
  await unmountSession()
})

it('disables checking for updates when external agent execution is disabled', async () => {
  const { capabilities, verify, saveConnection } = requests()
  capabilities.mockResolvedValue(createExternalAgentCapabilities({ enabled: false }))
  const { unmountSession } = await setup()

  const refresh = page.getByRole('button', { name: 'Check for updates', exact: true })
  await expect.element(refresh).toBeDisabled()
  await refresh.hover()
  await expect
    .element(
      page.getByText('External Agent execution is disabled in this deployment.', { exact: true }),
    )
    .toBeVisible()
  expect(verify).not.toHaveBeenCalled()
  expect(saveConnection).not.toHaveBeenCalled()
  await unmountSession()
})

it('checks again after canceling a technical update whose save result is unknown', async () => {
  const { verify, saveConnection } = requests()
  verify
    .mockResolvedValueOnce(
      createExternalVerification({ warnings: { technical: ['streaming_removed'], business: [] } }),
    )
    .mockResolvedValueOnce(
      createExternalVerification({
        warnings: { technical: ['output_modes_narrowed'], business: [] },
      }),
    )
  const saving = hold(saveConnection)
  const { unmountSession } = await setup()
  const review = page.getByRole('dialog', { name: 'Agent Card updates', exact: true })

  const refresh = await checkForAgentCardUpdates()
  await expect
    .element(review.getByText('Streaming is no longer supported.', { exact: true }))
    .toBeVisible()
  await review.getByRole('button', { name: 'Save changes', exact: true }).click()
  const cancel = review.getByRole('button', { name: 'Cancel', exact: true })
  await expect.element(cancel).toBeDisabled()
  saving.reject(apiError({ status: 503, message: 'Service unavailable' }))
  await expect.element(cancel).toBeEnabled()
  await cancel.click()
  await expect.element(review).not.toBeInTheDocument()

  await refresh.click()
  await expect
    .element(review.getByText('Supported output formats have been narrowed.', { exact: true }))
    .toBeVisible()
  expect(verify).toHaveBeenCalledTimes(2)
  expect(saveConnection).toHaveBeenCalledOnce()
  await review.getByRole('button', { name: 'Cancel', exact: true }).click()
  await unmountSession()
})

it('requires approval for technical changes and shows each saved change on its own row', async () => {
  const proof = createExternalVerification({
    capabilities: { streaming: false, traceability_supported: true },
    warnings: {
      business: ['agent_info_changed', 'skills_changed'],
      technical: ['input_modes_narrowed', 'streaming_removed'],
    },
  })
  requests().verify.mockResolvedValueOnce(proof).mockResolvedValueOnce(proof)
  const { unmountSession } = await setup()
  const review = page.getByRole('dialog', { name: 'Agent Card updates', exact: true })

  const refresh = await checkForAgentCardUpdates()
  await expect.element(review.getByText('What changes if you save')).toBeVisible()
  await expect.element(review.getByText(/Streaming is no longer supported/)).toBeVisible()
  await expect
    .element(review)
    .not.toMatchTextContent(/service information has changed|agent_info_changed/i)
  expect(requests().saveConnection).not.toHaveBeenCalled()
  await review.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(review).not.toBeInTheDocument()
  await expect.element(refresh).toHaveFocus()
  expect(requests().saveConnection).not.toHaveBeenCalled()

  await refresh.click()
  await review.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(review).not.toBeInTheDocument()
  const updated = notification('Agent Card updated.')
  const skills = updated.getByText('Agent skills have changed.', { exact: true })
  const inputFormats = updated.getByText('Supported input formats have been narrowed.', {
    exact: true,
  })
  const streaming = updated.getByText('Streaming is no longer supported.', { exact: true })
  await expect.element(skills).toBeVisible()
  await expect.element(inputFormats).toBeVisible()
  await expect.element(streaming).toBeVisible()
  await expect
    .element(updated)
    .not.toMatchTextContent(/service information has changed|agent_info_changed/i)
  expect(inputFormats.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    skills.element().getBoundingClientRect().bottom,
  )
  expect(streaming.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    inputFormats.element().getBoundingClientRect().bottom,
  )
  expect(requests().saveConnection).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: server.detail.asset.id },
    body: {
      verification_id: proof.verification_id,
      expected_revision_id: server.detail.connection.revision_id,
      idempotency_key: expect.any(String),
    },
  })
  await unmountSession()
})
