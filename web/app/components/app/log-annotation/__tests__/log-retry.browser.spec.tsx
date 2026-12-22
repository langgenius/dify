import { render } from 'vitest-browser-react'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import LogAnnotation from '../index'

const emptyPage = () => ({ page: 1, limit: 10, total: 0, has_more: false, data: [] })
const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        annotations: { count: { get: () => ({ count: 0 }) } },
        chatConversations: { get: emptyPage },
        completionConversations: { get: emptyPage },
        workflowAppLogs: { get: emptyPage },
      },
    },
  },
})

it.each([
  ['advanced-chat', 'chatConversations'],
  ['completion', 'completionConversations'],
  ['workflow', 'workflowAppLogs'],
] as const)(
  'retries a failed %s log request before showing an empty result',
  async (mode, endpoint) => {
    const list = fake.console.apps.byAppId[endpoint].get
    list.mockRejectedValueOnce(apiError({ status: 503, message: 'Service unavailable' }))
    const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
      accountProfile: { timezone: 'UTC' },
      currentWorkspace: { role: 'editor' },
    })
    seedAppDetail(
      queryClient,
      createAppDetailFixture({ id: TEST_APP_ID, mode, enable_site: false }),
    )
    const { wrapper: UrlState } = createNuqsTestWrapper()
    const screen = await render(
      <Providers>
        <UrlState>
          <div className="h-dvh">
            <LogAnnotation appId={TEST_APP_ID} pageType="log" />
          </div>
        </UrlState>
      </Providers>,
    )

    const table = screen.getByRole('table')
    const empty = table.getByText('appLog.table.empty.element.title')
    const retry = table.getByRole('button', { name: 'common.operation.retry' })
    await expect.element(table.getByRole('alert')).toHaveTextContent('appLog.loadFailed')
    await expect.element(empty).not.toBeInTheDocument()
    await retry.click()
    await expect.element(empty).toBeVisible()
    await expect.element(retry).not.toBeInTheDocument()
    expect(list).toHaveBeenCalledTimes(2)
  },
)
