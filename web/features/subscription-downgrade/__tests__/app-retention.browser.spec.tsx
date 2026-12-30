import type {
  AppRetentionAdjustmentResponse,
  AppRetentionCandidateResponse,
} from '@dify/contracts/api/console/billing/types.gen'
import { focusManager } from '@tanstack/react-query'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import explore from '@/i18n/locales/en-US/explore.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import { consoleQuery } from '@/service/console'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { unavailableAppRetentionAdjustment } from '@/test/fixtures/app'
import { AppRetention } from '../app-retention'

vi.unmock('react-i18next')

const appId = '10000000-0000-4000-8000-000000000001'
const workflowId = '10000000-0000-4000-8000-000000000002'
const agentId = '10000000-0000-4000-8000-000000000003'
const adjustmentId = '10000000-0000-4000-8000-000000000004'
const aliceId = '10000000-0000-4000-8000-000000000005'
const windowStarted = new Date()
const deadline = new Date(windowStarted.getTime() + 6 * 24 * 60 * 60 * 1000)

function candidate(
  id: string,
  name: string,
  mode: string,
  enabled: boolean,
): AppRetentionCandidateResponse {
  return {
    id,
    name,
    mode,
    kind: mode === 'agent' ? 'agent' : 'app',
    created_at: windowStarted.toISOString(),
    updated_at: windowStarted.toISOString(),
    enabled,
    status: enabled ? 'normal' : 'disabled',
    icon_url: null,
  }
}

const openAdjustment: AppRetentionAdjustmentResponse = {
  adjustment_id: adjustmentId,
  window_started_at: windowStarted.toISOString(),
  deadline_at: deadline.toISOString(),
  status: 'open',
  can_confirm: true,
  limit: 2,
  total_count: 3,
  active_count: 2,
  disabled_count: 1,
  selected_app_ids: [appId, workflowId],
  selected_agent_ids: [],
  candidates: [
    {
      ...candidate(appId, 'Support Assistant', 'chat', true),
      created_by: aliceId,
      author_name: 'Alice',
      tags: [{ id: '10000000-0000-4000-8000-000000000006', name: 'Customer Support', type: 'app' }],
    },
    {
      ...candidate(workflowId, 'Sales Workflow', 'workflow', true),
      created_by: null,
      author_name: null,
      tags: [],
    },
    {
      ...candidate(agentId, 'Research Agent', 'agent', false),
      created_by: aliceId,
      author_name: 'Alice',
      tags: [{ id: '10000000-0000-4000-8000-000000000007', name: 'Research', type: 'agent' }],
    },
  ],
}

const fake = setupFakeApi(() => {
  let adjustment = openAdjustment
  return {
    console: {
      billing: {
        appRetentionAdjustment: {
          get: () => adjustment,
          confirm: {
            post: ({ body }) => {
              adjustment = {
                ...adjustment,
                status: 'confirmed',
                can_confirm: false,
                selected_app_ids: body.app_ids ?? [],
                selected_agent_ids: body.agent_ids ?? [],
              }
              return adjustment
            },
          },
        },
      },
      workspaces: {
        current: {
          summary: {
            get: () => ({
              id: TEST_WORKSPACE_ID,
              name: 'Workspace',
              role: 'owner',
              plan: null,
              credits: null,
            }),
          },
        },
      },
    },
  }
})

async function renderRetention(
  role: 'owner' | 'admin' | null = 'owner',
  cachedAdjustment?: AppRetentionAdjustmentResponse,
  plan: 'sandbox' | 'team' = 'sandbox',
) {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    currentWorkspace: role ? { role, plan } : null,
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  if (cachedAdjustment)
    queryClient.setQueryData(
      consoleQuery.billing.appRetentionAdjustment.get.queryKey(),
      cachedAdjustment,
    )
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app, common, explore, requestErrors } },
    keySeparator: false,
  })
  return render(
    <I18nextProvider i18n={i18n}>
      <AppRetention fallback={<p>App limit reached</p>} />
    </I18nextProvider>,
    { wrapper },
  )
}

it('keeps the existing quota notice for an Admin', async () => {
  const screen = await renderRetention('admin')
  await expect.element(screen.getByText('App limit reached')).toBeVisible()
  expect(fake.console.billing.appRetentionAdjustment.get).not.toHaveBeenCalled()
})

// spec: app-availability/resolve-app-retention-before-showing-the-quota-notice
it('shows the retention notice directly after checking the workspace role and open window', async () => {
  const workspace = hold(fake.console.workspaces.current.summary.get)
  const retention = hold(fake.console.billing.appRetentionAdjustment.get)
  const screen = await renderRetention(null)
  const quotaNotice = screen.getByText('App limit reached')

  await workspace.arrived
  expect(quotaNotice.elements()).toHaveLength(0)
  workspace.release()

  await retention.arrived
  expect(quotaNotice.elements()).toHaveLength(0)
  retention.release()

  await expect.element(screen.getByRole('button', { name: 'Choose apps to keep' })).toBeVisible()
  expect(quotaNotice.elements()).toHaveLength(0)
})

// spec: app-availability/resolve-app-retention-before-showing-the-quota-notice
it('waits for the initial check when the cache says there is no open window', async () => {
  const retention = hold(fake.console.billing.appRetentionAdjustment.get)
  const screen = await renderRetention('owner', unavailableAppRetentionAdjustment)
  const quotaNotice = screen.getByText('App limit reached')

  await retention.arrived
  expect(quotaNotice.elements()).toHaveLength(0)
  retention.release()

  await expect.element(screen.getByRole('button', { name: 'Choose apps to keep' })).toBeVisible()
  expect(quotaNotice.elements()).toHaveLength(0)
})

// spec: app-availability/resolve-app-retention-before-showing-the-quota-notice
it('keeps the existing quota notice after the window closes', async () => {
  fake.use({
    console: {
      billing: {
        appRetentionAdjustment: {
          get: () => ({
            ...openAdjustment,
            status: 'expired',
            can_confirm: false,
          }),
        },
      },
    },
  })

  const screen = await renderRetention()
  await expect.poll(() => fake.console.billing.appRetentionAdjustment.get.mock.calls.length).toBe(1)
  await expect.element(screen.getByText('App limit reached')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'Choose apps to keep' }))
    .not.toBeInTheDocument()
})

// spec: app-availability/resolve-app-retention-before-showing-the-quota-notice
it('removes a cached open selection when the owner loses permission', async () => {
  const check = hold(fake.console.billing.appRetentionAdjustment.get)
  const screen = await renderRetention('owner', openAdjustment)
  await check.arrived
  const action = screen.getByRole('button', { name: 'Choose apps to keep' })
  await expect.element(action).toBeDisabled()
  check.reject(
    apiError({
      status: 403,
      code: 'app_retention_selection_forbidden',
      message: 'Selection is no longer allowed.',
    }),
  )
  await expect.element(screen.getByText('App limit reached')).toBeVisible()
  await expect.element(action).not.toBeInTheDocument()
})

// spec: app-availability/show-the-last-day-to-change-a-downgrade-selection
it.each([
  { plan: 'sandbox', deadlineAt: '2027-01-05T15:00:00Z', expected: 'January 4' },
  { plan: 'sandbox', deadlineAt: '2027-01-04T23:59:59Z', expected: 'January 4' },
  { plan: 'team', deadlineAt: '2027-01-05T15:00:00Z', expected: 'January 5' },
] as const)(
  'shows $expected for $plan with a $deadlineAt cutoff',
  async ({ plan, deadlineAt, expected }) => {
    vi.setSystemTime(new Date('2026-12-29T16:00:00Z'))
    onTestFinished(() => {
      vi.useRealTimers()
    })
    fake.use({
      console: {
        billing: {
          appRetentionAdjustment: {
            get: () => ({
              ...openAdjustment,
              window_started_at: '2026-12-29T15:00:00Z',
              deadline_at: deadlineAt,
            }),
          },
        },
      },
    })
    const screen = await renderRetention('owner', undefined, plan)
    await expect
      .element(screen.getByText(`change this selection once by ${expected}.`, { exact: false }))
      .toBeVisible()
    await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
    const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
    await expect
      .element(dialog.getByText(`If you don’t confirm by ${expected}`, { exact: false }))
      .toBeVisible()
    const deadlineText =
      plan === 'sandbox'
        ? 'All other apps and agents remain disabled.'
        : 'All other apps will be disabled.'
    const warning =
      plan === 'sandbox'
        ? explore['appRetention.downgradeWarning']
        : explore['appRetention.warning']
    await expect.element(dialog.getByText(deadlineText, { exact: false })).toBeVisible()
    await expect
      .element(dialog.getByRole('button', { name: 'Confirm selection' }))
      .toHaveAccessibleDescription(warning)
  },
)

// spec: app-availability/filter-a-retention-selection-without-losing-choices
it('uses the service defaults and preserves selections through type filtering and search', async () => {
  const screen = await renderRetention()
  const trigger = screen.getByRole('button', { name: 'Choose apps to keep' })
  await trigger.click()
  const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
  await expect.element(dialog.getByRole('checkbox', { name: /Sales Workflow/ })).toBeChecked()
  await expect.element(dialog.getByRole('checkbox', { name: /Research Agent/ })).toBeDisabled()
  const hint = dialog.getByText(explore['appRetention.replaceHint'])
  await expect.element(hint).toBeVisible()
  await dialog.getByRole('checkbox', { name: /Support Assistant/ }).click()
  await expect.element(hint).not.toBeInTheDocument()
  await dialog.getByRole('combobox', { name: 'Types' }).click()
  await screen.getByRole('option', { name: 'Agent' }).click()
  await dialog.getByRole('searchbox', { name: 'Search apps' }).fill('research')
  await dialog.getByRole('checkbox', { name: /Research Agent/ }).click()
  await expect.element(dialog.getByText('2 of 2 selected')).toBeVisible()
  await dialog.getByRole('button', { name: 'Close' }).click()
  await expect.element(trigger).toHaveFocus()
  expect(fake.console.billing.appRetentionAdjustment.confirm.post).not.toHaveBeenCalled()
})

// spec: app-availability/filter-a-retention-selection-without-losing-choices
it('filters Apps and Agents by tag and creator while retaining hidden choices', async () => {
  const screen = await renderRetention()
  await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
  const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
  const tags = dialog.getByRole('combobox', { name: 'Tags' })
  const researchAgent = dialog.getByRole('checkbox', { name: /Research Agent/ })
  const supportApp = dialog.getByRole('checkbox', { name: /Support Assistant/ })
  const salesApp = dialog.getByRole('checkbox', { name: /Sales Workflow/ })

  await tags.click()
  await screen.getByRole('option', { name: 'Customer Support' }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(supportApp).toBeChecked()
  await expect.element(researchAgent).not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'Clear', exact: true }).click()

  await tags.click()
  await screen.getByRole('option', { name: 'Research', exact: true }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(researchAgent).toBeDisabled()
  await expect.element(supportApp).not.toBeInTheDocument()
  await expect.element(dialog.getByText('2 of 2 selected')).toBeVisible()
  await dialog.getByRole('button', { name: 'Clear', exact: true }).click()

  await dialog.getByRole('combobox', { name: 'Creators' }).click()
  await screen.getByRole('option', { name: 'Alice' }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(salesApp).not.toBeInTheDocument()
  await supportApp.click()
  await researchAgent.click()
  await dialog.getByRole('button', { name: 'Confirm selection' }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  expect(fake.console.billing.appRetentionAdjustment.confirm.post).toHaveBeenCalledExactlyOnceWith({
    body: { adjustment_id: adjustmentId, app_ids: [workflowId], agent_ids: [agentId] },
  })
})

// spec: app-availability/confirm-a-shared-retention-selection-once
it('submits app and agent IDs to the current adjustment and removes the notice on success', async () => {
  const screen = await renderRetention()
  await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
  const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
  await dialog.getByRole('checkbox', { name: /Support Assistant/ }).click()
  await dialog.getByRole('checkbox', { name: /Research Agent/ }).click()
  await dialog.getByRole('button', { name: 'Confirm selection' }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(screen.getByText('App limit reached')).toBeVisible()
  expect(fake.console.billing.appRetentionAdjustment.confirm.post).toHaveBeenCalledExactlyOnceWith({
    body: { adjustment_id: adjustmentId, app_ids: [workflowId], agent_ids: [agentId] },
  })
})

// spec: app-availability/reject-a-changed-retention-window-without-resubmitting-an-earlier-draft
it('blocks an old draft on tab return while checking for confirmation in another tab', async () => {
  onTestFinished(() => focusManager.setFocused(undefined))
  const screen = await renderRetention()
  await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
  const confirm = screen.getByRole('button', { name: 'Confirm selection' })
  await expect.element(confirm).toBeEnabled()
  const refresh = hold(fake.console.billing.appRetentionAdjustment.get)
  focusManager.setFocused(false)
  focusManager.setFocused(true)
  await refresh.arrived
  await expect.element(confirm).toBeDisabled()
  refresh.resolve({ ...openAdjustment, status: 'confirmed', can_confirm: false })
  await expect.element(screen.getByText('App limit reached')).toBeVisible()
  await expect.element(confirm).not.toBeInTheDocument()
  expect(fake.console.billing.appRetentionAdjustment.confirm.post).not.toHaveBeenCalled()
})

// spec: app-availability/reject-a-changed-retention-window-without-resubmitting-an-earlier-draft
it('refreshes the selection when another session already confirmed the adjustment', async () => {
  let confirmed = false
  fake.use({
    console: {
      billing: {
        appRetentionAdjustment: {
          get: () =>
            confirmed
              ? { ...openAdjustment, status: 'confirmed', can_confirm: false }
              : openAdjustment,
          confirm: {
            post: () => {
              confirmed = true
              throw apiError({
                status: 409,
                code: 'app_retention_adjustment_already_confirmed',
                message: 'The selection has already been confirmed.',
              })
            },
          },
        },
      },
    },
  })
  const screen = await renderRetention()
  await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
  await screen.getByRole('button', { name: 'Confirm selection' }).click()

  await expect.element(screen.getByText('App limit reached')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'Choose apps to keep' }))
    .not.toBeInTheDocument()
  expect(fake.console.billing.appRetentionAdjustment.confirm.post).toHaveBeenCalledTimes(1)
})

it('retains the draft when the confirmation can be retried', async () => {
  fake.use({
    console: {
      billing: {
        appRetentionAdjustment: {
          confirm: {
            post: () => {
              throw apiError({
                status: 503,
                code: 'billing_unavailable',
                message: 'Billing is temporarily unavailable.',
              })
            },
          },
        },
      },
    },
  })
  const screen = await renderRetention()
  await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
  const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
  await dialog.getByRole('checkbox', { name: /Support Assistant/ }).click()
  await dialog.getByRole('checkbox', { name: /Research Agent/ }).click()
  await dialog.getByRole('button', { name: 'Confirm selection' }).click()

  await expect
    .element(dialog.getByRole('alert'))
    .toHaveTextContent(requestErrors['code.billing_unavailable'])
  await expect.element(dialog.getByRole('checkbox', { name: /Research Agent/ })).toBeChecked()
  await expect.element(dialog.getByRole('button', { name: 'Confirm selection' })).toBeEnabled()
})
