import type { useAgentInputTruncationWarnings } from './use-agent-input-truncation-warnings'
import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Trans, useTranslation } from 'react-i18next'

export function AgentInputTruncationWarnings({
  warnings,
  resolveNodeTitle,
}: NonNullable<ReturnType<typeof useAgentInputTruncationWarnings>>) {
  const { i18n } = useTranslation(['workflowAgent'])
  const numberFormat = new Intl.NumberFormat(i18n.language)

  return (
    <div className="flex flex-col gap-1">
      {warnings.map(({ selector, original_characters, limit, sent_characters }) => {
        const [nodeId, ...path] = selector
        const title = resolveNodeTitle(nodeId)
        const variable = title ? [title, ...path].join('.') : selector.join('.')

        return (
          <Alert key={JSON.stringify(selector)} type="warning">
            <AlertDescription>
              <Trans
                ns="workflowAgent"
                i18nKey={($) => $['nodes.agent.inputTextTruncationWarning']}
                values={{
                  variable,
                  original: numberFormat.format(original_characters),
                  limit: numberFormat.format(limit),
                  sent: numberFormat.format(sent_characters),
                }}
                components={{ variable: <strong /> }}
              />
            </AlertDescription>
          </Alert>
        )
      })}
    </div>
  )
}
