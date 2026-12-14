export type DocumentStatusFields = {
  enabled?: boolean | null
  archived?: boolean | null
  display_status?: string | null
  indexing_status?: string | null
}

const TERMINAL_STATUS_DISPLAYS = new Set(['available', 'enabled', 'disabled', 'archived'])
const INDEXING_DISPLAY_MAP: Record<string, string> = {
  waiting: 'queuing',
  parsing: 'indexing',
  cleaning: 'indexing',
  splitting: 'indexing',
  indexing: 'indexing',
  paused: 'paused',
  error: 'error',
}

/** Derives display_status from indexing_status, enabled, archived, and an existing display_status. */
export function resolveDocumentDisplayStatus(
  current: DocumentStatusFields,
): string | null | undefined {
  const normalizedDisplay = current.display_status?.toLowerCase()
  if (current.indexing_status === 'completed')
    return current.archived ? 'archived' : current.enabled ? 'available' : 'disabled'

  if (current.indexing_status) {
    if (current.indexing_status !== 'error' && normalizedDisplay === 'paused') return 'paused'
    const mapped = INDEXING_DISPLAY_MAP[current.indexing_status]
    if (mapped) return mapped
  }

  if (normalizedDisplay !== undefined && TERMINAL_STATUS_DISPLAYS.has(normalizedDisplay))
    return current.archived ? 'archived' : current.enabled ? 'available' : 'disabled'

  return current.display_status
}

/** Computes the next enabled, archived, and display_status values for a document status action. */
export function resolveNextDocumentStatus(
  current: DocumentStatusFields,
  action: string,
): Pick<DocumentStatusFields, 'enabled' | 'archived' | 'display_status'> {
  let enabled = Boolean(current.enabled)
  let archived = Boolean(current.archived)

  switch (action) {
    case 'enable':
      enabled = true
      break
    case 'disable':
      enabled = false
      break
    case 'archive':
      archived = true
      break
    case 'un_archive':
      archived = false
      break
  }

  return {
    enabled,
    archived,
    display_status: resolveDocumentDisplayStatus({
      ...current,
      enabled,
      archived,
    }),
  }
}
