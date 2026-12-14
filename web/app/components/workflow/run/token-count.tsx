import { useTranslation } from 'react-i18next'

export function RunTokenCount({
  tokens,
  preserveUnknownTokens,
}: {
  tokens?: number
  preserveUnknownTokens: boolean
}) {
  const { t, i18n } = useTranslation(['agentRoster'])
  if (preserveUnknownTokens && tokens == null)
    return (
      <span>{t(($) => $['external.overview.testRun.notProvided'], { ns: 'agentRoster' })}</span>
    )

  const value = preserveUnknownTokens
    ? new Intl.NumberFormat(i18n.language).format(tokens ?? 0)
    : String(tokens ?? 0)
  return (
    <span>{t(($) => $['external.overview.testRun.tokens'], { ns: 'agentRoster', value })}</span>
  )
}
