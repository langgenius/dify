import type { ConversationItem, DifyBuilderActionPayloadChange } from '../../types'
import type { KnowledgeRetrievalV2SpaceSummary } from '@/app/components/workflow/nodes/knowledge-retrieval-v2/types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Fieldset } from '@langgenius/dify-ui/fieldset'
import { useQuery } from '@tanstack/react-query'
import { memo, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AddKnowledgeSpace from '@/app/components/workflow/nodes/knowledge-retrieval-v2/components/add-knowledge-space'
import { consoleQuery } from '@/service/console'
import { useDifyBuilderLocale } from '../../i18n/use-builder-locale'
const spacePrefix = 'knowledge-fs:'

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
    const [manualSpaces, setManualSpaces] = useState<KnowledgeRetrievalV2SpaceSummary[]>([])
    const { data: knowledgeEnabled } = useQuery(
      consoleQuery.features.get.queryOptions({
        select: (features) => features.enable_knowledge_fs,
      }),
    )
    const resources = [
      ...recommendations,
      ...manualSpaces
        .filter(
          (space) =>
            !recommendations.some(
              (resource) => resource.id === spacePrefix + space.control_space_id,
            ),
        )
        .map((space) => ({
          id: spacePrefix + space.control_space_id,
          label: space.name,
          meta: '',
          readiness: undefined,
        })),
    ]

    const resourceListId = useId()
    const [selected, setSelected] = useState(() => resources.map((resource) => resource.id))
    const selectedIds = new Set(selected)
    const selectedSpaces = resources
      .filter((resource) => selectedIds.has(resource.id) && resource.id.startsWith(spacePrefix))
      .map((resource) => ({
        control_space_id: resource.id.slice(spacePrefix.length),
        name: resource.label,
      }))
    const emitPayload = (
      resourceIds: string[],
      manual: KnowledgeRetrievalV2SpaceSummary[] = manualSpaces,
    ) => {
      onActionPayloadChange('confirm_resources', {
        resource_ids: resourceIds,
        ...(manual.length
          ? {
              resource_labels: Object.fromEntries(
                manual.map((space) => [spacePrefix + space.control_space_id, space.name]),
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
              className="group/resource flex cursor-pointer items-start gap-2 rounded-[10px] border border-transparent bg-background-section px-3 py-2.5 text-text-secondary transition-colors hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover has-focus-visible:outline-2 has-focus-visible:outline-offset-0 has-focus-visible:outline-state-accent-solid has-focus-visible:outline-solid has-data-checked:border-state-accent-solid/30 has-data-checked:bg-util-colors-blue-brand-blue-brand-50 has-data-checked:text-text-primary has-data-checked:hover:border-state-accent-solid/30 has-data-checked:hover:bg-util-colors-blue-brand-blue-brand-50 has-data-disabled:cursor-not-allowed has-data-disabled:opacity-50"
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
                className="focus-visible:outline-0"
                onCheckedChange={(checked) => {
                  const next = checked
                    ? [...selected, resource.id]
                    : selected.filter((id) => id !== resource.id)
                  setSelected(next)
                  emitPayload(next)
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
        {knowledgeEnabled && (
          <Fieldset disabled={busy} className="mt-2 flex items-center gap-1">
            <span className="system-xs-medium text-text-secondary">
              {t(($) => $['nodes.knowledgeRetrievalV2.knowledgeSpaces'], { ns: 'workflow' })}
            </span>
            <AddKnowledgeSpace
              selectedSpaces={selectedSpaces}
              onChange={(spaces) => {
                const next = [
                  ...selected.filter(
                    (id) => !id.startsWith(spacePrefix) && !id.startsWith('knowledge:'),
                  ),
                  ...spaces.map((space) => spacePrefix + space.control_space_id),
                ]
                setManualSpaces(spaces)
                setSelected(next)
                emitPayload(next, spaces)
              }}
            />
          </Fieldset>
        )}
      </>
    )
  },
)
