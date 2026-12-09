import type {
  GetWebAppWhitelistSubjectsRes,
  SubjectAccountData,
} from '@dify/contracts/enterprise/types.gen'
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
}: GetWebAppWhitelistSubjectsRes): AccessControlSubjects {
  return {
    groups: (groups ?? []).flatMap((group) => {
      if (!group.id || !group.name || group.groupSize === undefined) return []
      return [{ id: group.id, name: group.name, groupSize: group.groupSize }]
    }),
    members: (members ?? []).flatMap((member) => {
      const account = toAccessControlAccount(member)
      return account ? [account] : []
    }),
  }
}

export function hasWhitelistSubjects(response: GetWebAppWhitelistSubjectsRes) {
  const { groups, members } = selectWhitelistSubjects(response)
  return groups.length > 0 || members.length > 0
}
