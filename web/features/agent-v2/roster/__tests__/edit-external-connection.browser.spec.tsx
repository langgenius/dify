import { page, userEvent } from 'vite-plus/test/browser'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { createExternalAgentReferences } from '@/test/console/external-agents'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createDeferred } from '@/test/deferred'
import { apiError } from '@/test/fake-api'
import {
  createEditConnectionFixture,
  dialog,
  endpoint,
  token,
  verify,
} from './edit-external-connection-fixture'
import { createExternalOperation, createExternalVerification } from './external-connection-fixture'

vi.unmock('react-i18next')

// boundary: observe events at the Amplitude integration.
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))

beforeEach(() => vi.mocked(trackEvent).mockClear())

const { requests, server, setup } = createEditConnectionFixture()
const workspace = { workspace_id: TEST_WORKSPACE_ID, workspace_plan: 'team', mode: 'edit' }

it('keeps the endpoint guide available for an existing connection', async () => {
  await setup()
  await dialog().getByRole('button', { name: 'A2A endpoint', exact: true }).click()
  const help = page.getByRole('dialog', { name: 'A2A endpoint', exact: true })
  await expect
    .element(help.getByRole('link', { name: /^Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/build/new-agent/external-agents#connect',
    )
})

it('enables verification only while the connection has edits and disables it again when restored', async () => {
  await setup()
  await expect.element(verify()).toBeDisabled()
  await endpoint().fill('https://my-change.example.test/agent')
  await expect.element(verify()).toBeEnabled()
  await endpoint().fill('https://agents.example.test/contract')
  await expect.element(verify()).toBeDisabled()
  await token().fill('replacement-token')
  await expect.element(verify()).toBeEnabled()
  await token().fill('')
  await expect.element(verify()).toBeDisabled()
  expect(requests().verify).not.toHaveBeenCalled()
  expect(requests().save).not.toHaveBeenCalled()
})

it('keeps an edited connection open when its backdrop is pressed', async () => {
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  const backdrop = document.elementFromPoint(4, 4)
  if (!(backdrop instanceof HTMLElement))
    throw new TypeError('Expected the dialog backdrop at the page corner.')
  await userEvent.click(backdrop, { position: { x: 4, y: 4 } })
  await expect.element(dialog()).toBeVisible()
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
})

it.each([
  [
    'an unpunctuated generic server reason',
    () =>
      apiError({ code: 'bad_request', status: 400, message: 'Could not verify the connection' }),
  ],
  [
    'a punctuated generic server reason',
    () =>
      apiError({ code: 'bad_request', status: 400, message: 'Could not verify the connection.' }),
  ],
])('shows only the fixed verification title when editing with %s', async (_, error) => {
  requests().verify.mockRejectedValueOnce(error())
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  const alert = dialog().getByRole('alert')
  await expect.element(alert).toHaveTextContent('Could not verify the connection.')
  expect(requests().save).not.toHaveBeenCalled()
})

it('keeps a saved Bearer credential without sending a mask and saves the verified connection revision', async () => {
  requests().verify.mockResolvedValue(
    createExternalVerification({
      warnings: {
        technical: ['streaming_removed'],
        business: ['agent_info_changed', 'skills_changed'],
      },
      auth_check: 'passed_for_read_endpoint',
    }),
  )
  await setup()
  await expect.element(token()).toHaveValue('')
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  await expect
    .element(dialog().getByText('What changes if you save', { exact: true }))
    .toBeVisible()
  await expect.element(dialog().getByText('Connection verified', { exact: true })).toBeVisible()
  await expect
    .element(dialog().getByText('Streaming is no longer supported.', { exact: true }))
    .toBeVisible()
  await expect
    .element(
      dialog().getByText(
        'Workflows that require streaming may fail. Review the workflows using this agent before saving.',
        { exact: true },
      ),
    )
    .toBeVisible()
  await expect
    .element(dialog().getByText('Agent skills have changed.', { exact: true }))
    .toBeVisible()
  await expect
    .element(dialog())
    .not.toMatchTextContent(/service information has changed|agent_info_changed/i)
  expect(requests().verify).toHaveBeenCalledExactlyOnceWith({
    body: {
      endpoint: 'https://my-change.example.test/agent',
      auth_type: 'bearer',
      credential_action: 'keep',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: '33333333-3333-4333-8333-333333333333',
    },
  })
  expect(requests().save).not.toHaveBeenCalled()
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().save).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: server.detail.asset.id },
    body: {
      verification_id: createExternalVerification().verification_id,
      expected_revision_id: '33333333-3333-4333-8333-333333333333',
      idempotency_key: expect.any(String),
    },
  })
  expect(vi.mocked(trackEvent).mock.calls).toEqual([
    ['external_agent_connect', { ...workspace, action: 'opened' }],
    ['external_agent_connect', { ...workspace, action: 'verify_succeeded' }],
    [
      'external_agent_connect',
      {
        ...workspace,
        action: 'saved',
        external_agent_id: server.detail.asset.id,
      },
    ],
  ])
})

it('keeps verified settings editable, invalidates their proof, and saves the refreshed proof on Enter', async () => {
  const saving = createDeferred<ReturnType<typeof createExternalOperation>>()
  requests()
    .verify.mockResolvedValueOnce(createExternalVerification())
    .mockResolvedValueOnce(
      createExternalVerification({ verification_id: '99999999-9999-4999-8999-999999999999' }),
    )
  requests().save.mockReturnValueOnce(saving.promise)
  await setup()
  await endpoint().fill('https://first-change.example.test/agent')
  await token().fill('replacement-token')
  await verify().click()
  await expect.element(dialog().getByText('Connection verified', { exact: true })).toBeVisible()
  await expect.element(endpoint()).toBeEnabled()

  await endpoint().fill('https://second-change.example.test/agent')
  await expect
    .element(dialog().getByText('Connection verified', { exact: true }))
    .not.toBeInTheDocument()
  await expect.element(verify()).toBeEnabled()
  await expect.element(token()).toHaveValue('replacement-token')

  await verify().click()
  await expect.element(dialog().getByText('Connection verified', { exact: true })).toBeVisible()
  await endpoint().click()
  await userEvent.keyboard('{Enter}')
  await expect.element(endpoint()).toBeDisabled()
  await expect.element(token()).toBeDisabled()
  await expect.element(dialog().getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  await expect.element(dialog().getByLabelText('Close', { exact: true })).toBeDisabled()
  saving.resolve(createExternalOperation({ kind: 'connection' }))
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(requests().verify).toHaveBeenLastCalledWith({
    body: {
      endpoint: 'https://second-change.example.test/agent',
      auth_type: 'bearer',
      credential_action: 'replace',
      credential: 'replacement-token',
      agent_id: server.detail.asset.id,
      expected_connection_revision_id: '33333333-3333-4333-8333-333333333333',
    },
  })
  expect(requests().save).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: server.detail.asset.id },
    body: {
      verification_id: '99999999-9999-4999-8999-999999999999',
      expected_revision_id: '33333333-3333-4333-8333-333333333333',
      idempotency_key: expect.any(String),
    },
  })
})

it('shows a fixed save failure title and keeps the draft after a generic server rejection', async () => {
  requests().save.mockRejectedValueOnce(apiError({ status: 400, message: 'Bad Request' }))
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  await dialog().getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .element(dialog().getByRole('alert'))
    .toMatchTextContent('Could not save the connection.')
  await expect.element(dialog().getByRole('alert')).toMatchTextContent('Bad Request')
  await expect.element(endpoint()).toHaveValue('https://my-change.example.test/agent')
  await expect.element(verify()).toBeEnabled()
  await dialog().getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(vi.mocked(trackEvent).mock.calls).toEqual([
    ['external_agent_connect', { ...workspace, action: 'opened' }],
    ['external_agent_connect', { ...workspace, action: 'verify_succeeded' }],
    ['external_agent_connect', { ...workspace, action: 'abandoned', has_verified: true }],
  ])
})

it('shows the referenced apps in the verified connection review before saving', async () => {
  requests().references.mockResolvedValue(
    createExternalAgentReferences({
      apps: [
        {
          app_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
          name: 'Contract approval',
          status: 'normal',
          mode: 'workflow',
          node_ids: ['review'],
          icon_type: null,
          icon: null,
          icon_background: null,
          icon_url: null,
        },
        {
          app_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
          name: 'Legal assistant',
          status: 'normal',
          mode: 'advanced-chat',
          node_ids: ['legal'],
          icon_type: null,
          icon: null,
          icon_background: null,
          icon_url: null,
        },
        {
          app_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
          name: 'Procurement review',
          status: 'normal',
          mode: 'workflow',
          node_ids: ['procurement'],
          icon_type: null,
          icon: null,
          icon_background: null,
          icon_url: null,
        },
      ],
    }),
  )
  await setup()
  await endpoint().fill('https://my-change.example.test/agent')
  await verify().click()
  await expect.element(dialog().getByText('3 apps use this agent', { exact: true })).toBeVisible()
  await expect.element(dialog().getByText('Contract approval', { exact: true })).toBeVisible()
  await expect
    .element(dialog().getByRole('link', { name: 'Legal assistant', exact: true }))
    .toHaveAttribute('href', '/app/bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb/workflow')
  await expect.element(dialog().getByText('Procurement review', { exact: true })).toBeVisible()
  expect(requests().references).toHaveBeenCalledWith({
    params: { agent_id: server.detail.asset.id },
  })
  expect(requests().save).not.toHaveBeenCalled()
})
