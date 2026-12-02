export type DocumentStatusFields = {
  enabled?: boolean | null
  archived?: boolean | null
  display_status?: string | null
  indexing_status?: string | null
}

const TERMINAL_STATUS_DISPLAYS = new Set(['available', 'enabled', 'disabled', 'archived'])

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

  const normalizedDisplay = current.display_status?.toLowerCase()
  const canUpdateDisplayStatus =
    current.indexing_status === 'completed' ||
    (normalizedDisplay !== undefined && TERMINAL_STATUS_DISPLAYS.has(normalizedDisplay))

  const display_status = canUpdateDisplayStatus
    ? archived
      ? 'archived'
      : enabled
        ? 'available'
        : 'disabled'
    : current.display_status

  return { enabled, archived, display_status }
}
