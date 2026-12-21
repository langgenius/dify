import { useTranslation } from 'react-i18next'
import { readTextField } from './agent-call-presentation'

function artifactText(value: unknown): string {
  if (value == null) return ''
  if (Array.isArray(value)) return value.map(artifactText).filter(Boolean).join('\n')
  if (typeof value === 'object')
    return Object.entries(value)
      .flatMap(([key, item]) => {
        const text = artifactText(item)
        return text ? [`${key}: ${text}`] : []
      })
      .join('\n')
  return typeof value === 'string' ? value.trim() : JSON.stringify(value)
}

export function AgentCallInputGap({ gap }: { gap: object }) {
  const { t } = useTranslation(['agentV2'])
  const missing = readTextField(gap, 'missing_input')
  const completed = readTextField(gap, 'completed_work')
  const artifacts =
    'artifacts' in gap && Array.isArray(gap.artifacts) ? artifactText(gap.artifacts) : ''

  function reasonLabel() {
    switch (readTextField(gap, 'reason')) {
      case 'parent_input_unavailable':
        return t(($) => $['agentDetail.configure.answer.call.gapUnavailable'])
      case 'parent_input_timeout':
        return t(($) => $['agentDetail.configure.answer.call.gapTimeout'])
      case 'parent_input_unconfirmed':
        return t(($) => $['agentDetail.configure.answer.call.gapUnconfirmed'])
      default:
        return t(($) => $['agentDetail.configure.answer.call.gapUnknown'])
    }
  }

  return (
    <div className="flex flex-col gap-1 system-xs-regular wrap-break-word whitespace-pre-wrap text-text-secondary">
      <p className="system-xs-medium">{reasonLabel()}</p>
      {!!missing?.trim() && (
        <p>{t(($) => $['agentDetail.configure.answer.call.missingInput'], { value: missing })}</p>
      )}
      {!!completed?.trim() && (
        <p>
          {t(($) => $['agentDetail.configure.answer.call.completedWork'], { value: completed })}
        </p>
      )}
      {!!artifacts && (
        <p>
          <span className="system-xs-medium">
            {t(($) => $['agentDetail.configure.answer.call.artifacts'])}
          </span>
          {'\n'}
          {artifacts}
        </p>
      )}
    </div>
  )
}
