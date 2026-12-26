import type { DifyBuilderReceiptSnapshot } from '@dify/contracts/api/console/dify-builder/types.gen'
import type { BuilderText } from '../i18n/resolve-text'
import type { ConversationItem, DifyBuilderActiveInteraction, DifyBuilderDecision } from '../types'

type InteractionResponsePayload = Extract<
  ConversationItem,
  { kind: 'interaction_response' }
>['payload']
type FormInteraction = DifyBuilderActiveInteraction & {
  card: Extract<ConversationItem, { kind: 'form' }>
}
type ResourceInteraction = DifyBuilderActiveInteraction & {
  card: Extract<ConversationItem, { kind: 'resource_select' }>
}

export type InteractionResponseCopy = {
  renderText: (text: BuilderText | null | undefined) => string
  replyLanguage: string
  booleanFalse: string
  booleanTrue: string
  noResourcesSelected: string
}

// Mirror the persisted response formatter so the optimistic card does not
// change copy when the authoritative conversation item replaces it.
const displayInteractionValue = (value: unknown, copy: InteractionResponseCopy): string => {
  if (value == null || value === '') return '—'
  if (typeof value === 'boolean') return value ? copy.booleanTrue : copy.booleanFalse
  if (Array.isArray(value))
    return (
      value
        .map((item) => displayInteractionValue(item, copy))
        .filter(Boolean)
        .join(', ') || '—'
    )
  if (typeof value === 'object') {
    const namedValue = value as { filename?: unknown; name?: unknown }
    const name = namedValue.name || namedValue.filename
    if (typeof name === 'string' && name) return name
    return JSON.stringify(value)
  }
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'bigint' || typeof value === 'symbol')
    return String(value)
  return '—'
}

const choiceResponse = (
  decision: DifyBuilderDecision | null,
  payload: Record<string, unknown>,
  copy: InteractionResponseCopy,
): InteractionResponsePayload | null => {
  if (!decision || typeof payload.option_id !== 'string') return null
  const option = decision.options?.find((candidate) => candidate.id === payload.option_id)
  if (!option) return null

  const freeText = typeof payload.free_text === 'string' ? payload.free_text.trim() : ''
  return {
    reply_language: copy.replyLanguage,
    interaction_kind: 'choice',
    question: copy.renderText(decision.title),
    answer: freeText
      ? `${copy.renderText(option.label)} — ${freeText}`
      : copy.renderText(option.label),
    submitted_data: {
      option_id: option.id,
      ...(freeText ? { free_text: freeText } : {}),
    },
  }
}

const resourceResponse = (
  activeInteraction: ResourceInteraction,
  payload: Record<string, unknown>,
  copy: InteractionResponseCopy,
): InteractionResponsePayload | null => {
  if (!activeInteraction.card.payload.title) return null
  const selectedIds = Array.isArray(payload.resource_ids)
    ? payload.resource_ids.filter((value): value is string => typeof value === 'string')
    : []
  const labels = new Map(
    (activeInteraction.card.payload.recommended ?? []).map((resource) => [
      resource.id,
      resource.label,
    ]),
  )
  const manualLabels = payload.resource_labels
  if (manualLabels && typeof manualLabels === 'object') {
    for (const [id, label] of Object.entries(manualLabels)) {
      if (
        (id.startsWith('dataset:') || id.startsWith('knowledge-fs:')) &&
        typeof label === 'string'
      )
        labels.set(id, label)
    }
  }
  const selectedLabels = selectedIds.map((id) => labels.get(id) || id)

  return {
    reply_language: copy.replyLanguage,
    interaction_kind: 'resource',
    question: copy.renderText(activeInteraction.card.payload.title),
    answer: selectedLabels.join(', ') || copy.noResourcesSelected,
    submitted_data: { resource_ids: selectedIds },
  }
}

const formResponse = (
  actionId: string,
  activeInteraction: FormInteraction,
  payload: Record<string, unknown>,
  copy: InteractionResponseCopy,
): InteractionResponsePayload | null => {
  const card = activeInteraction.card
  if (!card.payload.title) return null
  const submittedValues =
    actionId === 'provide_testdata' && payload.inputs && typeof payload.inputs === 'object'
      ? (payload.inputs as Record<string, unknown>)
      : payload
  const submittedData: Record<string, unknown> = {}
  const fields = (card.payload.fields ?? []).map((field) => {
    const value = field.key in submittedValues ? submittedValues[field.key] : null
    submittedData[field.key] = value
    return {
      key: field.key,
      label: copy.renderText(field.label) || field.key,
      value,
      display_value: displayInteractionValue(value, copy),
    }
  })

  return {
    reply_language: copy.replyLanguage,
    interaction_kind: 'form',
    question: copy.renderText(card.payload.title),
    fields,
    submitted_data: submittedData,
  }
}

export const createOptimisticInteractionResponse = ({
  actionId,
  activeInteraction,
  copy,
  decision,
  payload,
}: {
  actionId: string
  activeInteraction: DifyBuilderActiveInteraction | null
  copy: InteractionResponseCopy
  decision: DifyBuilderDecision | null
  payload: Record<string, unknown>
}): InteractionResponsePayload | null => {
  if (actionId === 'confirm') return choiceResponse(decision, payload, copy)
  if (!activeInteraction || activeInteraction.action_id !== actionId) return null
  if (activeInteraction.card.kind === 'resource_select')
    return resourceResponse({ ...activeInteraction, card: activeInteraction.card }, payload, copy)
  if (activeInteraction.card.kind === 'form')
    return formResponse(
      actionId,
      { ...activeInteraction, card: activeInteraction.card },
      payload,
      copy,
    )
  return null
}

/** Public display metadata excludes all raw submitted values. */
export const receiptSnapshotFor = (
  receipt: InteractionResponsePayload,
  copy: InteractionResponseCopy,
): DifyBuilderReceiptSnapshot => ({
  interaction_kind: receipt.interaction_kind,
  reply_language: copy.replyLanguage,
  question: copy.renderText(receipt.question),
  answer: copy.renderText(receipt.answer),
  fields: (receipt.fields ?? []).map((field) => ({
    key: field.key,
    label: copy.renderText(field.label),
    display_value: copy.renderText(field.display_value),
  })),
})
