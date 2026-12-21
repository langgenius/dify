import type {
  GetWorkspacesCurrentSummaryResponse,
  MeteredCreditBalanceResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient, QueryKey } from '@tanstack/react-query'
import { TEST_WORKSPACE_ID } from './ids'
import { consoleQueryKey } from './operation-hooks'

export const currentWorkspaceQueryKey = consoleQueryKey('workspaces.current.summary.get')

const createCurrentWorkspaceFixture = (
  overrides: Partial<GetWorkspacesCurrentSummaryResponse> = {},
): GetWorkspacesCurrentSummaryResponse => ({
  id: TEST_WORKSPACE_ID,
  name: 'Workspace',
  plan: null,
  role: 'owner',
  credits: null,
  ...overrides,
})

export const createMeteredBalanceFixture = (
  overrides: Partial<MeteredCreditBalanceResponse> = {},
): MeteredCreditBalanceResponse => ({
  is_metered_v2: true,
  unit_version: 'v2_micro_1e6',
  bucket: 'paid',
  signed_balance: '99996848',
  display_signed_balance: '99.996848',
  effective_quota: '100000000',
  display_effective_quota: '100.000000',
  debt_amount: '0',
  display_debt_amount: '0.000000',
  in_flight_reserved: '0',
  available_for_reserve: '99996848',
  is_unlimited: false,
  ...overrides,
})

export const seedCurrentWorkspaceQuery = (
  queryClient: QueryClient,
  workspace: Partial<GetWorkspacesCurrentSummaryResponse> = {},
  queryKey: QueryKey = currentWorkspaceQueryKey,
) => {
  const data = createCurrentWorkspaceFixture(workspace)
  queryClient.setQueryData(queryKey, data)
  return data
}

export const ensureCurrentWorkspaceQuery = (
  queryClient: QueryClient,
  workspace: Partial<GetWorkspacesCurrentSummaryResponse> = {},
  queryKey: QueryKey = currentWorkspaceQueryKey,
) => {
  // oxlint-disable-next-line dify/no-query-data-type-parameters -- consoleQueryKey/QueryKey param is untagged so partial console mocks cannot supply a DataTag
  const existingWorkspace = queryClient.getQueryData<GetWorkspacesCurrentSummaryResponse>(queryKey)
  if (existingWorkspace === undefined)
    return seedCurrentWorkspaceQuery(queryClient, workspace, queryKey)

  return existingWorkspace
}
