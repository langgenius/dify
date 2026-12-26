import { zResourceUserAccessPolicies } from '@dify/contracts/api/console/workspaces/zod.gen'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RESOURCE_ACCESS_SETTINGS_PAGE_SIZE } from '@/app/components/access-rules-editor/constants'
import DatasetDetailContext from '@/context/dataset-detail'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetAccessConfigPage from '../index'

const request = vi.hoisted(() => vi.fn())
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request,
}))

const datasetContexts = Object.fromEntries(
  ['dataset-1', 'dataset-2'].map((id) => [
    id,
    {
      dataset: createDatasetFixture({ id, permission_keys: [DatasetACLPermission.AccessConfig] }),
    },
  ]),
)

function AccessConfig({ datasetId }: { datasetId: string }) {
  return (
    <ContextSelectorProvider context={DatasetDetailContext} value={datasetContexts[datasetId]!}>
      <DatasetAccessConfigPage datasetId={datasetId} />
    </ContextSelectorProvider>
  )
}

const policy = createAccessPolicyFixture({ resource_type: 'dataset' })
const sent: Request[] = []
const createUser = (id: string, name: string, policies = [policy]) =>
  zResourceUserAccessPolicies.parse({
    account: { account_id: id, account_name: name, email: `${id}@example.com` },
    access_policies: policies,
    roles: [],
  })

function setup(users = [createUser('evan', 'Evan')]) {
  const { wrapper } = createConsoleQueryWrapper({
    systemFeatures: { rbac_enabled: true },
  })
  const state = { users }
  request.mockImplementation(
    async (_url: string, _init: RequestInit, options: { request: Request }) => {
      const req = options.request
      sent.push(req.clone())
      const url = new URL(req.url)
      if (req.method === 'GET') {
        if (url.pathname.endsWith('/user-access-policies')) {
          const page = Number(url.searchParams.get('page'))
          const size = Number(url.searchParams.get('limit'))
          return Response.json({
            data: state.users.slice((page - 1) * size, page * size),
            pagination: {
              current_page: page,
              per_page: size,
              total_count: state.users.length,
              total_pages: Math.ceil(state.users.length / size),
            },
          })
        }
        if (url.pathname.endsWith('/whitelist_config'))
          return Response.json({ automatic_include_workspace_members: false })
        if (url.pathname.endsWith('/whitelist'))
          return Response.json({ account_ids: state.users.map((user) => user.account.account_id) })
        if (url.pathname.endsWith('/access-policy')) return Response.json({ items: [{ policy }] })
        if (url.pathname.endsWith('/members')) return Response.json({ accounts: [] })
      }
      if (req.method === 'DELETE') {
        const body = await req.json()
        state.users = state.users.filter(
          (user) => !body.account_ids.includes(user.account.account_id),
        )
        return Response.json({ result: 'success' })
      }
      throw new Error(`Unexpected request ${req.method} ${url.pathname}`)
    },
  )
  return render(<AccessConfig datasetId="dataset-1" />, { wrapper })
}

describe('DatasetAccessConfigPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sent.length = 0
  })

  it('batch removes members by their policy bindings', async () => {
    const user = userEvent.setup()
    setup([createUser('evan', 'Evan'), createUser('mia', 'Mia', [])])
    expect(await screen.findByRole('row', { name: /Mia/ })).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'common.operation.selectAll' }))
    await user.click(await screen.findByRole('button', { name: 'common.operation.delete' }))
    await user.click(
      within(screen.getByRole('alertdialog')).getByRole('button', {
        name: 'common.operation.sure',
      }),
    )

    expect(
      await screen.findByText('permission.accessRule.noUserAccessSettings'),
    ).toBeInTheDocument()
    const removals = sent.filter((req) => req.method === 'DELETE')
    expect(removals.map((req) => new URL(req.url).pathname)).toEqual([
      `/console/api/workspaces/current/rbac/datasets/dataset-1/access-policies/${policy.id}/member-bindings`,
      '/console/api/workspaces/current/rbac/datasets/dataset-1/access-policies/default/member-bindings',
    ])
    expect(await Promise.all(removals.map((req) => req.json()))).toEqual([
      { account_ids: ['evan'] },
      { account_ids: ['mia'] },
    ])
  })

  it('keeps the current members visible while another page of the same knowledge base loads', async () => {
    const user = userEvent.setup()
    setup(
      Array.from({ length: RESOURCE_ACCESS_SETTINGS_PAGE_SIZE + 1 }, (_, i) =>
        createUser(`user-${i}`, `Member ${i}`),
      ),
    )
    expect(await screen.findByRole('row', { name: /Member 0/ })).toBeInTheDocument()
    const respond = request.getMockImplementation()!
    const requestedNextPage = vi.fn()
    request.mockImplementation(async (...args) => {
      if (new URL(args[2].request.url).searchParams.get('page') === '2') {
        requestedNextPage()
        await new Promise(() => {})
      }
      return respond(...args)
    })

    await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))

    await waitFor(() => expect(requestedNextPage).toHaveBeenCalled())
    expect(screen.getByRole('row', { name: /Member 0/ })).toBeInTheDocument()
  })

  it('drops the previous members while another knowledge base loads', async () => {
    const { rerender } = setup()
    expect(await screen.findByRole('row', { name: /Evan/ })).toBeInTheDocument()
    const respond = request.getMockImplementation()!
    const requestedOtherDatasetMembers = vi.fn()
    request.mockImplementation(async (...args) => {
      const { pathname } = new URL(args[2].request.url)
      if (pathname.endsWith('/datasets/dataset-2/user-access-policies')) {
        requestedOtherDatasetMembers()
        await new Promise(() => {})
      }
      return respond(...args)
    })

    rerender(<AccessConfig datasetId="dataset-2" />)

    await waitFor(() => expect(requestedOtherDatasetMembers).toHaveBeenCalled())
    expect(screen.queryByRole('row', { name: /Evan/ })).not.toBeInTheDocument()
  })
})
