'use client'

import type { RefObject } from 'react'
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

function SingleKnowledgeSettingsForm({
  item,
  allBindings,
  unavailable,
  initialShowErrors = false,
  nameInputRef,
  onSave,
}: {
  item: AgentKnowledgeRetrievalItem
  allBindings: AgentKnowledgeRetrievalItem[]
  unavailable?: boolean
  initialShowErrors?: boolean
  nameInputRef: RefObject<HTMLInputElement | null>
  onSave: (updated: AgentKnowledgeRetrievalItem) => void
}) {
  const { t } = useTranslation(['agentV2', 'datasetSettings', 'knowledgeSpace'])
  const { t: tc } = useTranslation(['common'])
  const validationMessage = useKnowledgeValidationMessage()
  const isSpace = Boolean(item.controlSpaceId)

  // Only Classic composite settings (datasets / retrieval / metadata) need interactive draft state;
  // name & description stay uncontrolled via Base UI <Form> + defaultValue.
  const [classicDraft, setClassicDraft] = useState<AgentKnowledgeRetrievalItem>(() =>
    isSpace ? item : withConditionIds(item),
  )
  const [showCompositeErrors, setShowCompositeErrors] = useState(initialShowErrors)

  // Standalone edits derive space availability from the catalog query; nested edits receive it from the picker.
  const spacesQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      enabled: isSpace && !item.isMissing && unavailable === undefined,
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

  const title = item.name?.trim() || item.id
  const otherBindings = allBindings.filter((binding) => binding.id !== item.id)

  const validateField = (field: 'name' | 'description', value: unknown): string | null => {
    const candidate: AgentKnowledgeRetrievalItem = {
      ...(isSpace ? item : classicDraft),
      [field]: typeof value === 'string' ? value : '',
    }
    const result = validateKnowledgeRetrievals([candidate], [...otherBindings, candidate])
    const issue = result.byId[item.id]?.[field]
    return issue ? (validationMessage(issue) ?? null) : null
  }

  // Snapshot field-level errors once when auto-opened after a failed outer submit; Base UI clears each on edit.
  const [initialFieldErrors] = useState<Record<string, string> | undefined>(() => {
    if (!initialShowErrors) return undefined
    const result = validateKnowledgeRetrievals([item], allBindings)
    const itemErrors = result.byId[item.id]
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

  const activeBase = isSpace ? item : classicDraft
  const compositeValidation = validateKnowledgeRetrievals(
    [resolvedUnavailable ? { ...activeBase, isMissing: true } : activeBase],
    allBindings,
  )
  const compositeErrors = showCompositeErrors ? compositeValidation.byId[item.id] : undefined
  // Pick the first non-field error directly from compositeErrors so a stale uncontrolled name never masks it.
  const nonFieldIssueCode = showCompositeErrors
    ? resolvedUnavailable
      ? ('space_unavailable' as const)
      : (compositeErrors?.datasets ??
        compositeErrors?.query ??
        compositeErrors?.retrieval ??
        compositeErrors?.metadata)
    : undefined
  const submitErrorText = nonFieldIssueCode ? validationMessage(nonFieldIssueCode) : undefined

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          <span className="block truncate" title={title}>
            {title}
          </span>
        </DialogTitle>
        <DialogDescription>
          {isSpace
            ? t(($) => $['agentDetail.configure.knowledgeFs.title'])
            : t(($) => $['view.classic'], { ns: 'knowledgeSpace' })}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={tc(($) => $['operation.close'])} />
      </DialogHeader>

      <Form<SettingsFormValues>
        className="contents"
        errors={initialFieldErrors}
        onFormSubmit={(formValues) => {
          const description =
            formValues.description === '' && item.description === undefined
              ? undefined
              : formValues.description
          const candidate: AgentKnowledgeRetrievalItem = {
            ...activeBase,
            name: formValues.name,
            description,
          }
          const result = validateKnowledgeRetrievals(
            [resolvedUnavailable ? { ...candidate, isMissing: true } : candidate],
            [...otherBindings, candidate],
          )
          if (!result.isValid) {
            setShowCompositeErrors(true)
            return
          }
          onSave(candidate)
        }}
      >
        <DialogBody>
          <fieldset className="grid min-w-0 gap-4">
            <legend className="sr-only">{title}</legend>

            {resolvedUnavailable && (
              <Alert type="warning">
                <AlertDescription>
                  {t(($) => $['agentDetail.configure.knowledgeFs.unavailable'])}
                </AlertDescription>
              </Alert>
            )}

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

            {!isSpace && (
              <>
                <Separator decorative />
                <ClassicKnowledgeSettings
                  item={classicDraft}
                  onChange={(patch) => setClassicDraft((current) => ({ ...current, ...patch }))}
                  errors={compositeErrors}
                />
              </>
            )}
          </fieldset>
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
  const isClassic = !item.controlSpaceId

  return (
    <DialogContent
      initialFocus={nameInputRef}
      className={cn('max-h-[82dvh] w-xl overflow-hidden', isClassic && 'h-160')}
    >
      <SingleKnowledgeSettingsForm
        key={item.id}
        item={item}
        allBindings={allBindings}
        unavailable={unavailable}
        initialShowErrors={initialShowErrors}
        nameInputRef={nameInputRef}
        onSave={onSave}
      />
    </DialogContent>
  )
}
