import type { ConversationItem, DifyBuilderActionPayloadChange } from '../../types'
import type { KnowledgeOption } from './knowledge-picker'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { memo, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDifyBuilderLocale } from '../../i18n/use-builder-locale'
import { KnowledgePicker } from './knowledge-picker'

const isBindableKnowledge = (id: string) =>
  id.startsWith('dataset:') || id.startsWith('knowledge-fs:')

export const ResourcePicker = memo(
  ({
    item,
    busy,
    onActionPayloadChange,
  }: {
    item: Extract<ConversationItem, { kind: 'resource_select' }>
    busy: boolean
    onActionPayloadChange: DifyBuilderActionPayloadChange
  }) => {
    const locale = useDifyBuilderLocale()
    const { t } = useTranslation(['difyBuilder', 'workflow'], { lng: locale })
    const recommendations = item.payload.recommended ?? []
    const resources = recommendations.filter((r) => !isBindableKnowledge(r.id))
    const [selected, setSelected] = useState(() => resources.map((r) => r.id))
    const [knowledge, setKnowledge] = useState<KnowledgeOption[]>(() =>
      recommendations
        .filter((r) => isBindableKnowledge(r.id))
        .map((r) => ({ id: r.id, label: r.label, disabled_reason: null })),
    )
    const resourceListId = useId()
    const selectedIds = new Set(selected)
    const emitPayload = (other: string[], choices: KnowledgeOption[]) => {
      onActionPayloadChange('confirm_resources', {
        resource_ids: [...other, ...choices.map((choice) => choice.id)],
        ...(choices.length
          ? {
              resource_labels: Object.fromEntries(
                choices.map((choice) => [choice.id, choice.label]),
              ),
            }
          : {}),
      })
    }

    const resourceList = (
      <div className="-mx-1 flex flex-col gap-1">
        {resources.map((resource, index) => {
          const labelId = `${resourceListId}-${index}-label`
          const descriptionId = `${resourceListId}-${index}-description`
          return (
            <label
              key={resource.id}
              className="group/resource flex cursor-pointer items-start gap-2 rounded-[10px] border border-transparent bg-background-section px-3 py-2.5 text-text-secondary transition-colors hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover has-data-checked:border-state-accent-solid/30 has-data-checked:bg-util-colors-blue-brand-blue-brand-50 has-data-checked:text-text-primary has-data-checked:hover:border-state-accent-solid/30 has-data-checked:hover:bg-util-colors-blue-brand-blue-brand-50 has-data-disabled:cursor-not-allowed has-data-disabled:opacity-50"
            >
              <span className="min-w-0 flex-1">
                <span id={labelId} className="block system-sm-medium wrap-break-word">
                  {resource.label}
                </span>
                <span
                  id={descriptionId}
                  className="block system-xs-regular wrap-break-word text-text-tertiary group-has-data-checked/resource:text-text-secondary"
                >
                  {resource.meta}
                  {resource.meta && ' · '}
                  {resource.readiness == null
                    ? null
                    : resource.readiness === 'ready'
                      ? t(($) => $.resourceReady, { ns: 'difyBuilder' })
                      : resource.readiness === 'missing_config'
                        ? t(($) => $.resourceNeedsAuthorization, { ns: 'difyBuilder' })
                        : t(($) => $.resourceNeedsSetup, { ns: 'difyBuilder' })}
                </span>
              </span>
              <Checkbox
                aria-labelledby={labelId}
                aria-describedby={descriptionId}
                checked={selectedIds.has(resource.id)}
                disabled={busy}
                onCheckedChange={(checked) => {
                  const next = checked
                    ? [...selected, resource.id]
                    : selected.filter((id) => id !== resource.id)
                  setSelected(next)
                  emitPayload(next, knowledge)
                }}
              />
            </label>
          )
        })}
      </div>
    )

    return (
      <>
        {resourceList}
        <KnowledgePicker
          busy={busy}
          selected={knowledge}
          onChange={(choices) => {
            setKnowledge(choices)
            const other = selected.filter((id) => !id.startsWith('knowledge:'))
            setSelected(other)
            emitPayload(other, choices)
          }}
        />
      </>
    )
  },
)
