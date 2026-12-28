import type { RoleUpsertRequest } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps, ReactNode } from 'react'
import type { EditorRefs } from './editor-sheet'
import type { RequirementScope } from './permission-requirements'
import { Button } from '@langgenius/dify-ui/button'
import { Form } from '@langgenius/dify-ui/form'
import {
  SheetBody,
  SheetClose,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { NameFields } from './name-fields'
import { PermissionChanges } from './permission-changes'
import { getPermissionChanges } from './permission-diff'
import { findMissingRequirement } from './permission-requirements'
import { RequirementHint } from './requirement-hint'

const NO_KEYS: readonly string[] = []

/** Owns the draft of a role or a permission set: its name, description and permissions. */
export function EditorForm({
  saved,
  title,
  description,
  impact,
  requirementScope,
  error,
  isSaving,
  onSave,
  closeStateRef,
  initialFocusRef,
  children,
  ...nameFieldsProps
}: EditorRefs &
  Pick<
    ComponentProps<typeof NameFields>,
    'descriptionPlaceholder' | 'nameLabel' | 'namePlaceholder'
  > & {
    /** What is being edited, or none to create an item. */
    saved?: RoleUpsertRequest
    title: string
    description: string
    /** Who or what the changed permissions affect. */
    impact?: string
    requirementScope: RequirementScope
    error: unknown
    isSaving: boolean
    onSave: (body: Required<RoleUpsertRequest>) => void
    children: (
      keys: ReadonlySet<string>,
      onKeysChange: (keys: ReadonlySet<string>) => void,
      onFill: (keys: readonly string[]) => void,
    ) => ReactNode
  }) {
  const { t } = useTranslation(['common'])
  // The draft is compared with what it started from. The list keeps passing its latest data to an open
  // sheet, which would turn a change made elsewhere into one of this draft.
  const [initial] = useState(saved)
  const savedFields = { name: initial?.name ?? '', description: initial?.description ?? '' }
  const savedKeys = initial?.permission_keys ?? NO_KEYS
  const [fields, setFields] = useState(savedFields)
  const [keys, setKeys] = useState<ReadonlySet<string>>(() => new Set(savedKeys))
  // Gaps that were saved, or that came with the role or set to start from, are there on purpose.
  const [baselineKeys, setBaselineKeys] = useState(savedKeys)
  const errorMessage = useRequestErrorMessage(error)
  const changes = getPermissionChanges(savedKeys, keys)
  const requirement = findMissingRequirement(keys, baselineKeys, requirementScope)
  const isDirty =
    changes.length > 0 ||
    fields.name !== savedFields.name ||
    fields.description !== savedFields.description
  useImperativeHandle(closeStateRef, () => ({ isDirty, isSaving }), [isDirty, isSaving])

  return (
    <Form
      className="contents"
      onFormSubmit={() => {
        if (isSaving) return
        onSave({
          name: fields.name.trim(),
          description: fields.description.trim(),
          permission_keys: [...keys],
        })
      }}
    >
      <SheetHeader>
        <SheetTitle>{title}</SheetTitle>
        <SheetDescription>{description}</SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'])} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">
        <NameFields
          nameInputRef={saved ? undefined : initialFocusRef}
          value={fields}
          onValueChange={setFields}
          {...nameFieldsProps}
        />
        {children(keys, setKeys, (filledKeys) => {
          setKeys(new Set(filledKeys))
          setBaselineKeys(filledKeys)
        })}
      </SheetBody>
      <SheetFooter>
        <div className="min-w-32 flex-1">
          {errorMessage ? (
            <p role="alert" className="system-xs-regular text-text-destructive">
              {errorMessage}
            </p>
          ) : (
            saved &&
            changes.length > 0 && (
              <PermissionChanges
                changes={changes}
                impact={impact}
                isSummary={requirement !== undefined}
              />
            )
          )}
          <RequirementHint
            requirement={requirement}
            onGrant={(key) => setKeys(new Set([...keys, key]))}
          />
        </div>
        <SheetClose render={<Button />} disabled={isSaving}>
          {t(($) => $['operation.cancel'])}
        </SheetClose>
        <Button type="submit" variant="primary" disabled={saved && !isDirty} loading={isSaving}>
          {saved ? t(($) => $['operation.save']) : t(($) => $['operation.create'])}
        </Button>
      </SheetFooter>
    </Form>
  )
}
