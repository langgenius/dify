import type {
  ConversationLogExportFiltersResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import { useState } from 'react'

export const MAX_LOG_IDENTITIES_PER_SOURCE = 100

export const identityKey = ({ id, source }: LogExportIdentityLabel) => `${source}:${id}`

export function logIdentityFilters(identities: readonly LogExportIdentityLabel[] = []) {
  const end_user_ids = identities.filter(({ source }) => source === 'end-user').map(({ id }) => id)
  const account_ids = identities.filter(({ source }) => source === 'account').map(({ id }) => id)
  return {
    ...(end_user_ids.length ? { end_user_ids } : {}),
    ...(account_ids.length ? { account_ids } : {}),
  }
}

export function logIdentityLabels(
  filters: Pick<ConversationLogExportFiltersResponse, 'end_user_ids'> &
    Partial<Pick<ConversationLogExportFiltersResponse, 'account_ids'>>,
  options: readonly LogExportIdentityLabel[],
) {
  const label = (id: LogExportIdentityLabel['id'], source: LogExportIdentityLabel['source']) =>
    options.find((identity) => identity.id === id && identity.source === source)?.label || id
  return [
    ...filters.end_user_ids.map((id) => label(id, 'end-user')),
    ...(filters.account_ids ?? []).map((id) => label(id, 'account')),
  ]
}

export function useLogIdentityOptions({
  listedIdentities,
  hasSelectedIdentities,
  isPlaceholderData = false,
  initialSnapshot = [],
}: {
  listedIdentities: LogExportIdentityLabel[]
  hasSelectedIdentities: boolean
  isPlaceholderData?: boolean
  initialSnapshot?: LogExportIdentityLabel[]
}) {
  const [snapshot, setSnapshot] = useState<LogExportIdentityLabel[]>(
    hasSelectedIdentities ? initialSnapshot : [],
  )
  const options = hasSelectedIdentities ? snapshot : listedIdentities

  const captureSnapshotIfUnfiltered = (nextHasSelection: boolean) => {
    if (nextHasSelection && !hasSelectedIdentities) {
      setSnapshot(isPlaceholderData ? [] : listedIdentities)
    }
  }

  return {
    options,
    snapshot: hasSelectedIdentities ? snapshot : [],
    captureSnapshotIfUnfiltered,
  }
}
