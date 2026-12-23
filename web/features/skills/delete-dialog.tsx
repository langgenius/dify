'use client'

import type { SkillResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import {
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { SkillReferencesList, SkillReferencesListSkeleton } from './references'

export type DeleteSkillTarget = Pick<
  SkillResponse,
  'id' | 'name' | 'display_name' | 'reference_count'
>

export function DeleteSkillDialogContent({
  onDeleted,
  onPendingChange,
  referencedConfirmLabel,
  skill,
}: {
  onDeleted: () => void
  onPendingChange?: (pending: boolean) => void
  referencedConfirmLabel?: string
  skill: DeleteSkillTarget
}) {
  const { t } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const [confirmDeleteInput, setConfirmDeleteInput] = useState('')
  const deleteMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const referencesQuery = useQuery({
    ...consoleQuery.workspaces.current.skills.bySkillId.references.get.queryOptions({
      input: {
        params: {
          skill_id: skill.id,
        },
      },
    }),
    refetchOnMount: 'always',
  })
  const references = referencesQuery.data?.data ?? []
  const referenceCount = Math.max(skill.reference_count ?? 0, references.length)
  const isDeleteUnavailable =
    referencesQuery.isFetching ||
    !referencesQuery.isSuccess ||
    (referenceCount > 0 && confirmDeleteInput !== skill.display_name)
  const description =
    referenceCount > 0
      ? t(($) => $['skillManagement.deleteDialog.referencedDescription'], { count: referenceCount })
      : t(($) => $['skillManagement.deleteDialog.description'])

  const handleDelete = () => {
    if (deleteMutation.isPending || isDeleteUnavailable) return

    onPendingChange?.(true)
    deleteMutation.mutate(
      {
        params: {
          skill_id: skill.id,
        },
        body: {
          confirmation_name: referenceCount > 0 ? skill.display_name : skill.name,
        },
      },
      {
        onSuccess: () => {
          onDeleted()
        },
        onError: (error) => {
          toast.error(getErrorMessage(error) ?? t(($) => $['skillManagement.deleteFailed']))
        },
        onSettled: () => {
          onPendingChange?.(false)
        },
      },
    )
  }

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        handleDelete()
      }}
    >
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['skillManagement.deleteDialog.title'], { name: skill.display_name })}
        </AlertDialogTitle>
        <AlertDialogDescription>{description}</AlertDialogDescription>
      </AlertDialogHeader>
      {referenceCount > 0 && (
        <AlertDialogBody className="flex flex-col gap-2">
          {referencesQuery.isPending ? (
            <SkillReferencesListSkeleton
              count={referenceCount}
              maxHeight="max-h-[240px]"
              visibleLimit={5}
            />
          ) : (
            <SkillReferencesList
              compact
              maxHeight="max-h-[240px]"
              references={references}
              testId="skill-delete-reference-list"
              visibleLimit={5}
            />
          )}
          <Field name="confirm-skill-name">
            <FieldLabel>
              <Trans
                i18nKey={($) => $['skillManagement.deleteDialog.confirmInputLabel']}
                ns="skill"
                values={{ skillName: skill.display_name }}
                components={{
                  skillName: (
                    <span className="system-sm-semibold text-text-primary" translate="no" />
                  ),
                }}
              />
            </FieldLabel>
            <InputGroup>
              <InputGroupInput
                type="text"
                autoComplete="off"
                spellCheck={false}
                placeholder={t(($) => $['skillManagement.deleteDialog.confirmInputPlaceholder'])}
                value={confirmDeleteInput}
                onValueChange={setConfirmDeleteInput}
              />
              <InputGroupAddon align="inline-end">
                <Button
                  variant="tertiary"
                  size="sm"
                  onClick={() => setConfirmDeleteInput(skill.display_name)}
                >
                  {tCommon(($) => $['operation.fill'])}
                </Button>
              </InputGroupAddon>
            </InputGroup>
          </Field>
        </AlertDialogBody>
      )}
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={deleteMutation.isPending}>
          {tCommon(($) => $['operation.cancel'])}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton
          loading={deleteMutation.isPending}
          disabled={isDeleteUnavailable}
          type="submit"
        >
          {referenceCount > 0 && referencedConfirmLabel
            ? referencedConfirmLabel
            : tCommon(($) => $['operation.delete'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </form>
  )
}
