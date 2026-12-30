import { page } from 'vite-plus/test/browser'
import { AgentPermission } from '@/features/agent-v2/acl'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import RosterPage from '../page'

const activeId = '00000000-0000-4000-8000-000000000001'
const disabledId = '00000000-0000-4000-8000-000000000002'

setupFakeApi({
  console: {
    tags: { get: () => [] },
    agent: {
      get: () => ({
        data: [
          {
            ...createAgentFixture({
              id: activeId,
              name: 'Active Agent',
              permission_keys: [AgentPermission.Edit],
            }),
            status: 'active',
          },
          {
            ...createAgentFixture({
              id: disabledId,
              name: 'Disabled Agent',
              permission_keys: [AgentPermission.Edit],
            }),
            status: 'disabled',
            active_config_is_published: true,
          },
        ],
        page: 1,
        limit: 30,
        total: 2,
        has_more: false,
        publication_counts: { published: 1, drafts: 1 },
      }),
    },
  },
})

it('opens the plan dialog for an API-disabled Agent and blocks creating at the shared Cloud quota', async () => {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    features: { apps: { size: 5, limit: 5 } },
    currentWorkspace: { role: 'editor' },
    systemFeatures: { deployment_edition: 'CLOUD' },
    workspacePermissionKeys: [AgentPermission.Create],
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  await render(
    <ConsoleProvider>
      <UrlState>
        <div className="flex h-screen flex-col">
          <RosterPage />
        </div>
      </UrlState>
    </ConsoleProvider>,
  )

  const disabledAgent = page.getByRole('button', { name: 'Disabled Agent' })
  await expect
    .element(page.getByRole('link', { name: 'Active Agent' }))
    .toHaveAttribute('href', `/agents/${activeId}/configure`)
  await expect.element(page.getByRole('link', { name: 'Disabled Agent' })).not.toBeInTheDocument()
  await disabledAgent.click()
  const lock = page.getByRole('dialog', { name: 'app.studio.planLocked.agentTitle' })
  await expect.element(lock).toHaveAccessibleDescription('billing.planLimit.contactWorkspaceAdmin')
  await lock.getByRole('button', { name: 'common.operation.close' }).click()

  await page.getByRole('button', { name: 'common.operation.create' }).click()
  const quota = page.getByRole('dialog', { name: 'app.studio.activeAppLimit.title' })
  await expect
    .element(quota)
    .toHaveAccessibleDescription(
      'app.studio.activeAppLimit.description:{"count":5} billing.planLimit.contactWorkspaceAdmin',
    )
  await expect
    .element(page.getByRole('menuitem', { name: 'app.newApp.fromBlank' }))
    .not.toBeInTheDocument()
})
