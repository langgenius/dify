import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'

export const memberMatches = (account: AccountWithRoleResponse, searchValue: string) => {
  const query = searchValue.toLowerCase()
  return (
    (account.name || '').toLowerCase().includes(query) ||
    (account.email || '').toLowerCase().includes(query)
  )
}

export const filterMembers = (list: AccountWithRoleResponse[], searchValue: string) =>
  searchValue ? list.filter((account) => memberMatches(account, searchValue)) : list
