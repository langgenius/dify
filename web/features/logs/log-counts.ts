import { useTranslation } from 'react-i18next'

export type LogCounts = {
  rows: number
  rowUnit?: 'runs' | 'messages'
  logs?: number
  conversations?: number
}

export function useLogCountSummary(counts: LogCounts | undefined) {
  const { t } = useTranslation(['appLog'])
  const countParts: string[] = []
  if (counts) {
    if (counts.logs != null)
      countParts.push(t(($) => $['export.previewLogCount'], { ns: 'appLog', count: counts.logs }))
    if (counts.conversations != null) {
      countParts.push(
        t(($) => $['export.previewConversationCount'], {
          ns: 'appLog',
          count: counts.conversations,
        }),
      )
    }
    const rowCountKey =
      counts.rowUnit === 'runs'
        ? 'export.previewRunCount'
        : counts.rowUnit === 'messages'
          ? 'export.previewMessageCount'
          : 'export.previewRowCount'
    countParts.push(t(($) => $[rowCountKey], { ns: 'appLog', count: counts.rows }))
  }
  return countParts.join(' · ')
}
