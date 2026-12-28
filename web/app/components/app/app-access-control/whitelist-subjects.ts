import type { WebAppAllowedSubjectsResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { SubjectAccountData } from '@dify/contracts/enterprise/types.gen'
import type { AccessControlSubjects } from './specific-groups-or-members'
import type { AccessControlAccount } from '@/models/access-control'

export function toAccessControlAccount(
  account: SubjectAccountData | undefined,
): AccessControlAccount | undefined {
  if (!account?.id || !account.name || !account.email) return undefined
  return { id: account.id, name: account.name, email: account.email, avatar: account.avatar ?? '' }
}

export function selectWhitelistSubjects({
  groups,
  members,
}: WebAppAllowedSubjectsResponse): AccessControlSubjects {
  return {
    groups: groups.map(({ id, name, size }) => ({ id, name, groupSize: size })),
    members,
  }
}

export function hasWhitelistSubjects({ groups, members }: WebAppAllowedSubjectsResponse) {
  return groups.length > 0 || members.length > 0
}
