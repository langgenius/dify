import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, setupFakeApi } from '@/test/fake-api'
import AddAccessSubjectMenu from '../add-access-subject-menu'

const members = Array.from({ length: 21 }, (_, index) => ({
  id: `member-${index + 1}`,
  name: `Member ${index + 1}`,
  email: `member${index + 1}@example.com`,
  created_at: 1770000000,
  last_login_at: null,
  last_active_at: null,
  avatar: null,
  avatar_url: null,
  status: 'active',
  role: 'normal',
  roles: [],
}))

let failNextPage: boolean

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        members: {
          paginated: {
            get: (input) => {
              const { page = 1, limit = 20 } = input?.query ?? {}
              if (page === 2 && failNextPage)
                throw apiError({ status: 400, message: 'Page unavailable' })
              const end = page * limit
              return {
                data: members.slice(end - limit, end),
                total: members.length,
                workspace_total: members.length,
                workspace_pending: 0,
                page,
                limit,
                has_more: end < members.length,
              }
            },
          },
        },
      },
    },
  },
})

async function openPicker() {
  await page.viewport(1000, 800)
  const client = createConsoleQueryClient()
  onTestFinished(() => client.clear())
  const screen = await render(
    <QueryClientTestProvider queryClient={client}>
      <AddAccessSubjectMenu
        existingAccountIds={[]}
        updatingAccountId={null}
        onAddAccessSubject={vi.fn()}
      />
    </QueryClientTestProvider>,
  )
  await screen.getByRole('button', { name: 'common.operation.add' }).click()
  const dialog = screen.getByRole('dialog', { name: 'permission.accessRule.addMembersTitle' })
  const list = dialog.getByRole('menu')
  await expect.element(list.getByRole('menuitem', { name: /Member 1 member1@/ })).toBeVisible()
  return { dialog, list, requests: fake.console.workspaces.current.members.paginated.get }
}

it('loads the next batch by scrolling the open member picker', async () => {
  failNextPage = false
  const { list, requests } = await openPicker()
  const last = list.getByRole('menuitem', { name: /Member 21/ })
  await expect.element(last).not.toBeInTheDocument()
  await expect.element(list.getByRole('menuitem', { name: /loadMore/i })).not.toBeInTheDocument()
  expect(requests).toHaveBeenCalledTimes(1)

  await userEvent.wheel(list, { direction: 'down', times: 12 })

  await expect.element(last).toBeVisible()
  expect(requests).toHaveBeenCalledTimes(2)
  expect(requests).toHaveBeenLastCalledWith({ query: { page: 2, limit: 20, include_roles: false } })
})

it('keeps loaded members and stops auto-loading when the next batch fails', async () => {
  failNextPage = true
  const { dialog, list, requests } = await openPicker()
  await userEvent.wheel(list, { direction: 'down', times: 12 })
  await expect.poll(() => requests.mock.calls.length).toBe(2)

  await userEvent.wheel(list, { direction: 'up', times: 12 })
  await userEvent.wheel(list, { direction: 'down', times: 12 })

  await expect.element(list.getByRole('menuitem', { name: /Member 20/ })).toBeVisible()
  await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  expect(requests).toHaveBeenCalledTimes(2)
})
