import type {
  AppDetailWithSite,
  AppMode,
  WorkflowTriggerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import { screen, waitFor } from '@testing-library/react'
import { AccessMode } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/render'
import { installFakeApi } from '@/test/fake-api'
import {
  createAppDetailFixture,
  createAppModelConfigFixture,
  createAppSiteFixture,
} from '@/test/fixtures/app'
import { createRouterTestRenderer } from '@/test/navigation'
import { AppACLPermission } from '@/utils/permission'
import EmptyElement from '../empty-element'

const render = createRouterTestRenderer(renderWithoutRouter)

vi.mock('@/utils/var', () => ({
  basePath: '/base',
}))

const createApp = (mode: AppMode, overrides: Partial<AppDetailWithSite> = {}) =>
  createAppDetailFixture({
    id: 'test-app-id',
    permission_keys: [AppACLPermission.AccessPointView, AppACLPermission.ViewLayout],
    mode,
    workflow:
      mode === 'workflow' || mode === 'advanced-chat' ? { id: 'published', type: mode } : null,
    model_config: createAppModelConfigFixture(),
    site: createAppSiteFixture({
      access_token: 'test-token',
      app_base_url: 'https://app.example.com',
    }),
    ...overrides,
  })

function renderWorkflow(triggers: WorkflowTriggerResponse[]) {
  const appDetail = createApp('workflow')
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.triggers.get.queryKey({
      input: { params: { app_id: appDetail.id } },
    }),
    { data: triggers },
  )
  render(<EmptyElement appDetail={appDetail} />, { queryClient })
}

describe('EmptyElement', () => {
  it.each<{ mode: AppMode; path: string }>([
    { mode: 'chat', path: 'chat' },
    { mode: 'advanced-chat', path: 'chat' },
    { mode: 'agent-chat', path: 'chat' },
    { mode: 'completion', path: 'completion' },
    { mode: 'workflow', path: 'workflow' },
  ])('explains how to generate $mode logs and links to the published app', ({ mode, path }) => {
    if (mode === 'workflow') renderWorkflow([])
    else render(<EmptyElement appDetail={createApp(mode)} />)

    expect(screen.getByText(`appLog.table.empty.element.${path}`)).toBeVisible()
    expect(screen.getByText('appLog.table.empty.element.filters')).toBeVisible()
    const open = screen.getByRole('link', { name: /openWebApp/ })
    expect(open).toHaveAttribute('href', `https://app.example.com/base/${path}/test-token`)
    expect(open).toHaveAttribute('target', '_blank')
    expect(open).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByRole('link', { name: /accessMethods/ })).toHaveAttribute(
      'href',
      '/app/test-app-id/access-point',
    )
  })

  it.each([
    createApp('chat', { site: null }),
    createApp('chat', { site: createAppSiteFixture({ access_token: null }) }),
    createApp('chat', { enable_site: false }),
    createApp('completion', { model_config: null }),
    createApp('advanced-chat', { workflow: null }),
    createApp('workflow', { workflow: null }),
  ])('only offers access methods when the $mode site is unavailable', (appDetail) => {
    render(<EmptyElement appDetail={appDetail} />)
    expect(screen.getAllByRole('link')).toHaveLength(1)
    expect(screen.getByRole('link')).toHaveAttribute('href', '/app/test-app-id/access-point')
  })

  it('does not suggest manually running a trigger-based workflow', () => {
    renderWorkflow([
      {
        id: 'trigger-1',
        trigger_type: 'trigger-webhook',
        title: 'Webhook',
        node_id: 'trigger',
        provider_name: 'Webhook',
        icon: '',
        status: 'disabled',
        created_at: '2026-10-20T00:00:00Z',
        updated_at: '2026-10-20T00:00:00Z',
      },
    ])
    expect(screen.queryByRole('link', { name: /openWebApp/ })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /accessMethods/ })).toBeVisible()
  })

  it('keeps the guidance without links when the user can only view logs', () => {
    render(
      <EmptyElement
        appDetail={createApp('chat', { permission_keys: [AppACLPermission.LogAndAnnotation] })}
      />,
    )
    expect(screen.getByText('appLog.table.empty.element.chat')).toBeVisible()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it.each([true, false])('updates the Web App link when access changes to %s', async (result) => {
    onTestFinished(
      installFakeApi({
        console: {
          enterprise: {
            webAppAuth: {
              isUserAllowedToAccessWebApp: () => ({ result }),
            },
          },
        },
      }),
    )
    const appDetail = createApp('chat', { access_mode: AccessMode.ORGANIZATION })
    const queryClient = createConsoleQueryClient()
    queryClient.setQueryData(
      consoleQuery.enterprise.webAppAuth.isUserAllowedToAccessWebApp.queryKey({
        input: { query: { appId: appDetail.id } },
      }),
      { result: !result },
    )
    render(<EmptyElement appDetail={appDetail} />, {
      queryClient,
      systemFeatures: { webapp_auth: { enabled: true } },
    })
    expect(screen.getByRole('link', { name: /accessMethods/ })).toBeVisible()
    // The first request in this file also loads the enterprise contract.
    await waitFor(
      () => {
        expect(Boolean(screen.queryByRole('link', { name: /openWebApp/ }))).toBe(result)
      },
      { timeout: 4000 },
    )
  })
})
