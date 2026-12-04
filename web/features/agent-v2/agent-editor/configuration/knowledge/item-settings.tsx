'use client'

import type { ReactNode, RefObject } from 'react'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'
import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Separator } from '@langgenius/dify-ui/separator'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import {
  useKnowledgeValidationMessage,
  validateKnowledgeRetrievals,
} from '@/features/agent-v2/agent-composer/knowledge-validation'
import { consoleQuery } from '@/service/console'
import { ClassicKnowledgeSettings } from './classic-settings'
import { isSpaceUnavailable } from './space-availability'

type SettingsFormValues = {
  name: string
  description: string
}

type SharedFormProps = {
  item: AgentKnowledgeRetrievalItem
  allBindings: AgentKnowledgeRetrievalItem[]
  initialShowErrors?: boolean
  nameInputRef: RefObject<HTMLInputElement | null>
  onSave: (updated: AgentKnowledgeRetrievalItem) => void
}

// Metadata condition rows are keyed by id while editing; older saved conditions may lack one.
const withConditionIds = (item: AgentKnowledgeRetrievalItem): AgentKnowledgeRetrievalItem =>
  item.metadataFilteringConditions
    ? {
        ...item,
        metadataFilteringConditions: {
          ...item.metadataFilteringConditions,
          conditions: item.metadataFilteringConditions.conditions.map((condition) => ({
            ...condition,
            id: condition.id || uuid4(),
          })),
        },
      }
    : item

const resolveDescription = (nextValue: string, previousValue: string | undefined) =>
  nextValue === '' && previousValue === undefined ? undefined : nextValue

function useInitialFieldErrors(
  item: AgentKnowledgeRetrievalItem,
  allBindings: AgentKnowledgeRetrievalItem[],
  initialShowErrors: boolean,
) {
  const validationMessage = useKnowledgeValidationMessage()
  // Snapshot field-level errors once when auto-opened after a failed outer submit; Base UI clears each on edit.
  const [initialFieldErrors] = useState<Record<string, string> | undefined>(() => {
    if (!initialShowErrors) return undefined
    const itemErrors = validateKnowledgeRetrievals([item], allBindings).byId[item.id]
    if (!itemErrors) return undefined
    const fieldErrors: Record<string, string> = {}
    if (itemErrors.name) {
      const msg = validationMessage(itemErrors.name)
      if (msg) fieldErrors.name = msg
    }
    if (itemErrors.description) {
      const msg = validationMessage(itemErrors.description)
      if (msg) fieldErrors.description = msg
    }
    return Object.keys(fieldErrors).length > 0 ? fieldErrors : undefined
  })
  return initialFieldErrors
}

function SettingsFormShell({
  title,
  subtitle,
  isSpace,
  item,
  nameInputRef,
  initialFieldErrors,
  validateField,
  submitErrorText,
  onFormSubmit,
  topSlot,
  bottomSlot,
}: {
  title: string
  subtitle: string
  isSpace: boolean
  item: AgentKnowledgeRetrievalItem
  nameInputRef: RefObject<HTMLInputElement | null>
  initialFieldErrors?: Record<string, string>
  validateField: (field: 'name' | 'description', value: unknown) => string | null
  submitErrorText?: string
  onFormSubmit: (values: SettingsFormValues) => void
  topSlot?: ReactNode
  bottomSlot?: ReactNode
}) {
  const { t } = useTranslation(['agentV2', 'datasetSettings'])
  const { t: tc } = useTranslation(['common'])

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          <span className="block truncate" title={title}>
            {title}
          </span>
        </DialogTitle>
        <DialogDescription>{subtitle}</DialogDescription>
        <DialogHeaderCloseButton aria-label={tc(($) => $['operation.close'])} />
      </DialogHeader>

      <Form<SettingsFormValues>
        className="contents"
        errors={initialFieldErrors}
        onFormSubmit={onFormSubmit}
      >
        <DialogBody>
          <Fieldset className="grid gap-4">
            <FieldsetLegend className="sr-only">{title}</FieldsetLegend>

            {topSlot}

            <Field name="name" validate={(value) => validateField('name', value)}>
              <FieldLabel>
                <span>
                  {isSpace
                    ? t(($) => $['agentDetail.configure.knowledgeFs.alias'])
                    : t(($) => $['agentDetail.configure.knowledgeRetrieval.dialog.nameLabel'])}
                </span>
                <span aria-hidden className="ms-0.5 text-text-destructive">
                  *
                </span>
              </FieldLabel>
              <Input
                ref={nameInputRef}
                aria-required="true"
                maxLength={isSpace ? 120 : 255}
                defaultValue={item.name ?? ''}
              />
              <FieldError />
            </Field>

            <Field
              name="description"
              validate={isSpace ? (value) => validateField('description', value) : undefined}
            >
              <FieldLabel>
                {isSpace
                  ? t(($) => $['agentDetail.configure.knowledgeFs.bindingDescription'])
                  : t(($) => $['form.desc'], { ns: 'datasetSettings' })}
              </FieldLabel>
              <Textarea
                className={cn('resize-y', isSpace ? 'min-h-32' : 'min-h-16')}
                maxLength={isSpace ? 2000 : undefined}
                defaultValue={item.description ?? ''}
              />
              {isSpace && (
                <FieldDescription>
                  {t(($) => $['agentDetail.configure.knowledgeFs.bindingDescriptionHint'])}
                </FieldDescription>
              )}
              <FieldError />
            </Field>

            {bottomSlot}
          </Fieldset>
        </DialogBody>

        <DialogFooter>
          {submitErrorText && (
            <p
              role="alert"
              className="me-auto flex min-w-0 items-center gap-1.5 system-xs-medium text-text-destructive"
            >
              <span aria-hidden className="i-ri-error-warning-fill size-3.5 shrink-0" />
              <span className="min-w-0 truncate" title={submitErrorText}>
                {submitErrorText}
              </span>
            </p>
          )}
          <DialogClose render={<Button type="button" />}>
            {tc(($) => $['operation.cancel'])}
          </DialogClose>
          <Button type="submit" variant="primary">
            {tc(($) => $['operation.save'])}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}

/** Agent Knowledge Base settings: fully uncontrolled via Base UI <Form> (zero draft state). */
function AgentSpaceSettingsForm({
  item,
  allBindings,
  unavailable,
  initialShowErrors = false,
  nameInputRef,
  onSave,
}: SharedFormProps & { unavailable?: boolean }) {
  const { t } = useTranslation(['agentV2'])
  const validationMessage = useKnowledgeValidationMessage()
  const [showSubmitError, setShowSubmitError] = useState(initialShowErrors)
  const initialFieldErrors = useInitialFieldErrors(item, allBindings, initialShowErrors)

  const spacesQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      enabled: !item.isMissing && unavailable === undefined,
      input: (pageParam) => ({ query: { limit: 50, page: pageParam } }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
      meta: { errorToast: false },
    }),
  )
  const spaces = spacesQuery.data?.pages.flatMap((page) => page.data) ?? []
  const spacesById = new Map(spaces.map((space) => [space.control_space_id, space]))
  const resolvedUnavailable =
    unavailable ?? isSpaceUnavailable({ item, spacesById, query: spacesQuery })

  const otherBindings = allBindings.filter((binding) => binding.id !== item.id)
  const validateField = (field: 'name' | 'description', value: unknown) => {
    const candidate: AgentKnowledgeRetrievalItem = {
      ...item,
      [field]: typeof value === 'string' ? value : '',
    }
    const issue = validateKnowledgeRetrievals([candidate], [...otherBindings, candidate]).byId[
      item.id
    ]?.[field]
    return issue ? (validationMessage(issue) ?? null) : null
  }

  const nonFieldIssueCode = showSubmitError
    ? resolvedUnavailable
      ? ('space_unavailable' as const)
      : validateKnowledgeRetrievals([item], allBindings).byId[item.id]?.datasets
    : undefined

  return (
    <SettingsFormShell
      title={item.name?.trim() || item.id}
      subtitle={t(($) => $['agentDetail.configure.knowledgeFs.title'])}
      isSpace
      item={item}
      nameInputRef={nameInputRef}
      initialFieldErrors={initialFieldErrors}
      validateField={validateField}
      submitErrorText={nonFieldIssueCode ? validationMessage(nonFieldIssueCode) : undefined}
      topSlot={
        resolvedUnavailable && (
          <Alert type="warning">
            <AlertDescription>
              {t(($) => $['agentDetail.configure.knowledgeFs.unavailable'])}
            </AlertDescription>
          </Alert>
        )
      }
      onFormSubmit={(formValues) => {
        const candidate: AgentKnowledgeRetrievalItem = {
          ...item,
          name: formValues.name,
          description: resolveDescription(formValues.description, item.description),
        }
        const result = validateKnowledgeRetrievals(
          [resolvedUnavailable ? { ...candidate, isMissing: true } : candidate],
          [...otherBindings, candidate],
        )
        if (!result.isValid) {
          setShowSubmitError(true)
          return
        }
        onSave(candidate)
      }}
    />
  )
}

/** Classic Knowledge Base settings: name & description stay uncontrolled; composite controls own local draft. */
function ClassicKnowledgeSettingsForm({
  item,
  allBindings,
  initialShowErrors = false,
  nameInputRef,
  onSave,
}: SharedFormProps) {
  const { t } = useTranslation(['knowledgeSpace'])
  const validationMessage = useKnowledgeValidationMessage()
  const [classicDraft, setClassicDraft] = useState<AgentKnowledgeRetrievalItem>(() =>
    withConditionIds(item),
  )
  const [showCompositeErrors, setShowCompositeErrors] = useState(initialShowErrors)
  const initialFieldErrors = useInitialFieldErrors(item, allBindings, initialShowErrors)

  const otherBindings = allBindings.filter((binding) => binding.id !== item.id)
  const validateField = (field: 'name' | 'description', value: unknown) => {
    const candidate: AgentKnowledgeRetrievalItem = {
      ...classicDraft,
      [field]: typeof value === 'string' ? value : '',
    }
    const issue = validateKnowledgeRetrievals([candidate], [...otherBindings, candidate]).byId[
      item.id
    ]?.[field]
    return issue ? (validationMessage(issue) ?? null) : null
  }

  const compositeErrors = showCompositeErrors
    ? validateKnowledgeRetrievals([classicDraft], allBindings).byId[item.id]
    : undefined
  // Pick the first non-field error directly from compositeErrors so a stale uncontrolled name never masks it.
  const nonFieldIssueCode = showCompositeErrors
    ? (compositeErrors?.datasets ??
      compositeErrors?.query ??
      compositeErrors?.retrieval ??
      compositeErrors?.metadata)
    : undefined

  return (
    <SettingsFormShell
      title={item.name?.trim() || item.id}
      subtitle={t(($) => $['view.classic'], { ns: 'knowledgeSpace' })}
      isSpace={false}
      item={item}
      nameInputRef={nameInputRef}
      initialFieldErrors={initialFieldErrors}
      validateField={validateField}
      submitErrorText={nonFieldIssueCode ? validationMessage(nonFieldIssueCode) : undefined}
      bottomSlot={
        <>
          <Separator decorative />
          <ClassicKnowledgeSettings
            item={classicDraft}
            onChange={(patch) => setClassicDraft((current) => ({ ...current, ...patch }))}
            errors={compositeErrors}
          />
        </>
      }
      onFormSubmit={(formValues) => {
        const candidate: AgentKnowledgeRetrievalItem = {
          ...classicDraft,
          name: formValues.name,
          description: resolveDescription(formValues.description, item.description),
        }
        const result = validateKnowledgeRetrievals([candidate], [...otherBindings, candidate])
        if (!result.isValid) {
          setShowCompositeErrors(true)
          return
        }
        onSave(candidate)
      }}
    />
  )
}

/**
 * Single-item knowledge settings dialog content.
 * Composed inside a caller-owned `<Dialog handle={...}>` (standalone from Configure rows or nested in Add).
 */
export function AgentKnowledgeSettingsDialogContent({
  item,
  allBindings,
  unavailable,
  initialShowErrors = false,
  onSave,
}: {
  item: AgentKnowledgeRetrievalItem
  allBindings: AgentKnowledgeRetrievalItem[]
  unavailable?: boolean
  initialShowErrors?: boolean
  onSave: (updated: AgentKnowledgeRetrievalItem) => void
}) {
  const nameInputRef = useRef<HTMLInputElement>(null)
  const isSpace = Boolean(item.controlSpaceId)

  return (
    <DialogContent
      initialFocus={nameInputRef}
      className={cn('max-h-[82dvh] w-xl overflow-hidden', !isSpace && 'h-160')}
    >
      {isSpace ? (
        <AgentSpaceSettingsForm
          key={item.id}
          item={item}
          allBindings={allBindings}
          unavailable={unavailable}
          initialShowErrors={initialShowErrors}
          nameInputRef={nameInputRef}
          onSave={onSave}
        />
      ) : (
        <ClassicKnowledgeSettingsForm
          key={item.id}
          item={item}
          allBindings={allBindings}
          initialShowErrors={initialShowErrors}
          nameInputRef={nameInputRef}
          onSave={onSave}
        />
      )}
    </DialogContent>
  )
}
