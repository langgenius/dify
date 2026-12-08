'use client'

import type { TFunction } from 'i18next'
import type { AgentOrchestrateAddActionOptions } from '../add-actions-context'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { useAtomValue, useSetAtom } from 'jotai'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  agentComposerKnowledgeRetrievalsAtom,
  getVisibleKnowledgeRetrievals,
  removeKnowledgeRetrievalAtom,
} from '@/features/agent-v2/agent-composer/store-modules/knowledge'
import { agentKnowledgeFsEnabledAtom } from '@/features/knowledge-fs-availability/state'
import { useRegisterAgentOrchestrateAddAction } from '../add-actions-context'
import { ConfigureSectionAddButton } from '../common/add-button'
import { ConfigureSectionConfigurableItem } from '../common/configurable-item'
import { ConfigureSectionEmpty } from '../common/empty'
import { ConfigureSection } from '../common/section'
import { useAgentOrchestrateReadOnly } from '../read-only-context'
import { AgentKnowledgeRetrievalDialogContent } from './dialog'
import { AgentKnowledgeSettingsDialogContent } from './item-settings'

function KnowledgeRetrievalIcon() {
  return (
    <span className="flex size-5 shrink-0 items-center justify-center rounded-md border-[0.5px] border-divider-subtle bg-util-colors-green-green-500 p-0.75 text-text-primary-on-surface shadow-xs shadow-shadow-shadow-3">
      <span aria-hidden className="i-ri-book-open-line size-3.5" />
    </span>
  )
}

function getKnowledgeRetrievalName(item: AgentKnowledgeRetrievalItem, t: TFunction<['agentV2']>) {
  const nameKey = item.nameKey
  return item.name ?? (nameKey ? t(($) => $[nameKey]) : item.id)
}

function AgentKnowledgeRetrievalRow({
  badge,
  onDelete,
  onEdit,
  item,
}: {
  badge?: string
  onDelete: () => void
  onEdit?: () => void
  item: AgentKnowledgeRetrievalItem
}) {
  const { t } = useTranslation(['agentV2'])
  const itemName = getKnowledgeRetrievalName(item, t)

  return (
    <ConfigureSectionConfigurableItem
      badge={badge}
      icon={<KnowledgeRetrievalIcon />}
      label={itemName}
      editAriaLabel={t(($) => $['agentDetail.configure.knowledgeRetrieval.edit'], {
        name: itemName,
      })}
      removeAriaLabel={t(($) => $['agentDetail.configure.knowledgeRetrieval.remove'], {
        name: itemName,
      })}
      onEdit={onEdit}
      onRemove={onDelete}
    />
  )
}

export function AgentKnowledgeRetrieval({ disabled = false }: { disabled?: boolean }) {
  const { t } = useTranslation(['agentV2', 'knowledgeSpace'])
  const retrievals = useAtomValue(agentComposerKnowledgeRetrievalsAtom)
  const enabled = useAtomValue(agentKnowledgeFsEnabledAtom)
  const readOnly = useAgentOrchestrateReadOnly()
  const isReadOnly = readOnly || disabled
  const setRetrievals = useSetAtom(agentComposerKnowledgeRetrievalsAtom)
  const removeKnowledgeRetrieval = useSetAtom(removeKnowledgeRetrievalAtom)
  const [addDialog] = useState(() => createDialogHandle())
  const [settingsDialog] = useState(() => createDialogHandle<AgentKnowledgeRetrievalItem>())
  const addOptionsRef = useRef<AgentOrchestrateAddActionOptions | undefined>(undefined)
  const knowledgeRetrievalTip = t(
    ($) => $['agentDetail.configure.knowledgeRetrieval.empty.description'],
  )
  const retrievalListId = useId()

  const addRetrieval = (options?: AgentOrchestrateAddActionOptions) => {
    if (isReadOnly) return
    addOptionsRef.current = options
    addDialog.open(null)
  }

  const editRetrieval = (item: AgentKnowledgeRetrievalItem) => {
    if (isReadOnly) return
    addOptionsRef.current = undefined
    settingsDialog.openWithPayload(item)
  }

  const confirmBindings = (next: AgentKnowledgeRetrievalItem[]) => {
    const onAdded = addOptionsRef.current?.onAdded
    addOptionsRef.current = undefined
    addDialog.close()
    if (isReadOnly) return
    setRetrievals(next)
    const added = next.filter((item) => !retrievals.some((previous) => previous.id === item.id))
    if (added.length > 0) onAdded?.(added)
  }

  const saveSingleBinding = (updated: AgentKnowledgeRetrievalItem) => {
    settingsDialog.close()
    if (isReadOnly) return
    setRetrievals(retrievals.map((item) => (item.id === updated.id ? updated : item)))
  }

  useRegisterAgentOrchestrateAddAction('knowledge', disabled ? () => {} : addRetrieval)

  const visibleRetrievals = getVisibleKnowledgeRetrievals(retrievals, enabled)

  return (
    <>
      <ConfigureSection
        label={t(($) => $['agentDetail.configure.knowledgeRetrieval.label'])}
        labelId={`${retrievalListId}-label`}
        panelId={retrievalListId}
        tip={knowledgeRetrievalTip}
        description={
          disabled ? t(($) => $['agentDetail.configure.harness.minimal.knowledgeHint']) : undefined
        }
        panelContentClassName="flex flex-col gap-1"
        actions={
          !isReadOnly ? (
            <ConfigureSectionAddButton
              ariaLabel={t(($) => $['agentDetail.configure.knowledgeRetrieval.add'])}
              onClick={() => addRetrieval()}
            />
          ) : undefined
        }
      >
        {visibleRetrievals.length === 0 ? (
          <ConfigureSectionEmpty
            title={t(($) => $['agentDetail.configure.knowledgeRetrieval.empty.title'])}
            description={knowledgeRetrievalTip}
          />
        ) : (
          <div
            inert={disabled || undefined}
            className={disabled ? 'pointer-events-none opacity-60' : undefined}
          >
            {visibleRetrievals.map((item) => (
              <AgentKnowledgeRetrievalRow
                key={item.id}
                badge={
                  enabled
                    ? item.controlSpaceId
                      ? t(($) => $['view.agent'], { ns: 'knowledgeSpace' })
                      : t(($) => $['view.classic'], { ns: 'knowledgeSpace' })
                    : undefined
                }
                item={item}
                onDelete={() => removeKnowledgeRetrieval(item.id)}
                onEdit={() => editRetrieval(item)}
              />
            ))}
          </div>
        )}
      </ConfigureSection>
      {!isReadOnly && (
        <>
          <Dialog
            handle={addDialog}
            disablePointerDismissal
            onOpenChange={(open) => {
              if (!open) addOptionsRef.current = undefined
            }}
          >
            <AgentKnowledgeRetrievalDialogContent
              knowledgeFsEnabled={enabled}
              initialBindings={retrievals}
              onConfirm={confirmBindings}
            />
          </Dialog>
          <Dialog handle={settingsDialog} disablePointerDismissal>
            {({ payload }) =>
              payload && (
                <AgentKnowledgeSettingsDialogContent
                  item={payload}
                  allBindings={retrievals}
                  onSave={saveSingleBinding}
                />
              )
            }
          </Dialog>
        </>
      )}
    </>
  )
}
