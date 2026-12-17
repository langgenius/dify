'use client'
import type { AgentAppUpdatePayload } from '@dify/contracts/api/console/agent/types.gen'
import type { Ref } from 'react'
import type { AgentFormSource, AgentFormValues } from './agent-form'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Form } from '@langgenius/dify-ui/form'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  createAgentIconSelection,
  getAgentIconKey,
  readAgentFormValues,
  toAgentIconFields,
  useAgentFormAutoAvatar,
} from './agent-form'
import { AgentFormFields } from './agent-form-fields'

type EditAgentDialogContentProps = {
  agent: AgentFormSource
  pending: boolean
  onPreparingChange?: (preparing: boolean) => void
  onSubmit: (body: AgentAppUpdatePayload) => void
}

type EditAgentFormSessionProps = EditAgentDialogContentProps & {
  nameInputRef: Ref<HTMLInputElement>
}

function EditAgentFormSession({
  agent,
  nameInputRef,
  pending,
  onPreparingChange,
  onSubmit,
}: EditAgentFormSessionProps) {
  const { t } = useTranslation(['agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const [initialValues] = useState(() => ({
    fields: {
      description: agent.description ?? '',
      name: agent.name,
      role: agent.role ?? '',
    } satisfies AgentFormValues,
    icon: createAgentIconSelection(agent),
  }))
  const [fields, setFields] = useState<AgentFormValues>(initialValues.fields)
  const { autoAvatar, autoAvatarAction, busy, submitWithIcon } = useAgentFormAutoAvatar({
    defaultAuto: false,
    initialIcon: initialValues.icon,
    fields,
    pending,
    onPreparingChange,
  })
  const hasTextChanges =
    fields.name.trim() !== initialValues.fields.name.trim() ||
    fields.description.trim() !== initialValues.fields.description.trim() ||
    fields.role.trim() !== initialValues.fields.role.trim()
  const hasIconChanges =
    autoAvatar.isAutoActive ||
    getAgentIconKey(autoAvatar.manualIcon) !== getAgentIconKey(initialValues.icon)
  const hasChanges = hasTextChanges || hasIconChanges

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['roster.editDialog.title'], { ns: 'agentRoster' })}</DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $['roster.editDialog.description'], { ns: 'agentRoster' })}
        </DialogDescription>
        <DialogHeaderCloseButton
          aria-label={tCommon(($) => $['operation.close'])}
          disabled={busy}
        />
      </DialogHeader>
      <Form<AgentFormValues>
        className="contents"
        onChange={(event) => setFields(readAgentFormValues(event.currentTarget))}
        onFormSubmit={(formValues) => {
          if (!hasChanges) return
          submitWithIcon(formValues, (resolvedIcon) =>
            onSubmit({
              name: formValues.name.trim(),
              description: formValues.description.trim(),
              // Keep sending the trimmed role even when empty: omitting the field
              // preserves the current backing-agent role, while "" intentionally clears it.
              role: formValues.role.trim(),
              ...toAgentIconFields(resolvedIcon),
            }),
          )
        }}
      >
        <AgentFormFields
          ref={nameInputRef}
          defaultValues={initialValues.fields}
          icon={autoAvatar.displayIcon}
          iconAriaLabel={t(($) => $['roster.createForm.changeIcon'], { ns: 'agentRoster' })}
          onIconChange={autoAvatar.selectManualIcon}
          autoAvatarAction={autoAvatarAction}
        />
        <DialogFooter>
          <DialogClose disabled={busy} render={<Button type="button" className="min-w-18" />}>
            {tCommon(($) => $['operation.cancel'])}
          </DialogClose>
          <Button
            type="submit"
            variant="primary"
            className="min-w-18"
            disabled={!hasChanges}
            loading={busy}
          >
            {tCommon(($) => $['operation.save'])}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}

export function EditAgentDialogContent({
  agent,
  pending,
  onPreparingChange,
  onSubmit,
}: EditAgentDialogContentProps) {
  const nameInputRef = useRef<HTMLInputElement>(null)

  return (
    <DialogContent initialFocus={nameInputRef} className="w-130">
      <EditAgentFormSession
        agent={agent}
        nameInputRef={nameInputRef}
        pending={pending}
        onPreparingChange={onPreparingChange}
        onSubmit={onSubmit}
      />
    </DialogContent>
  )
}
