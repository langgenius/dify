'use client'
import type { AgentAppCopyPayload } from '@dify/contracts/api/console/agent/types.gen'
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
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import {
  createAgentIconSelection,
  readAgentFormValues,
  toAgentIconFields,
  useAgentFormAutoAvatar,
} from './agent-form'
import { AgentFormFields } from './agent-form-fields'

type DuplicateAgentDialogContentProps = {
  agent: AgentFormSource
  pending: boolean
  onPreparingChange?: (preparing: boolean) => void
  onSubmit: (body: AgentAppCopyPayload) => void
}

type DuplicateAgentFormSessionProps = DuplicateAgentDialogContentProps & {
  nameInputRef: Ref<HTMLInputElement>
}

const getDefaultCopyName = (name: string) => {
  const suffix = ' copy'
  return `${name.slice(0, 255 - suffix.length)}${suffix}`
}

function DuplicateAgentFormSession({
  agent: listedAgent,
  nameInputRef,
  pending,
  onPreparingChange,
  onSubmit,
}: DuplicateAgentFormSessionProps) {
  const { t } = useTranslation(['agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const queryClient = useQueryClient()
  const [initialValues] = useState(() => {
    const agent =
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({
          input: { params: { agent_id: listedAgent.id } },
        }),
      ) ?? listedAgent
    return {
      fields: {
        description: agent.description ?? '',
        name: getDefaultCopyName(agent.name),
        role: agent.role ?? '',
      } satisfies AgentFormValues,
      icon: createAgentIconSelection(agent),
      sourceName: agent.name,
    }
  })
  const [fields, setFields] = useState<AgentFormValues>(initialValues.fields)
  const { autoAvatar, autoAvatarAction, busy, submitWithIcon } = useAgentFormAutoAvatar({
    defaultAuto: false,
    initialIcon: initialValues.icon,
    fields,
    pending,
    onPreparingChange,
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['roster.duplicateDialog.title'], { ns: 'agentRoster' })}
        </DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $['roster.duplicateDialog.description'], {
            ns: 'agentRoster',
            name: initialValues.sourceName,
          })}
        </DialogDescription>
        <DialogHeaderCloseButton
          aria-label={tCommon(($) => $['operation.close'])}
          disabled={busy}
        />
      </DialogHeader>
      <Form<AgentFormValues>
        className="contents"
        onChange={(event) => setFields(readAgentFormValues(event.currentTarget))}
        onFormSubmit={(formValues) =>
          submitWithIcon(formValues, (resolvedIcon) =>
            onSubmit({
              name: formValues.name.trim(),
              description: formValues.description.trim(),
              role: formValues.role.trim(),
              ...toAgentIconFields(resolvedIcon),
            }),
          )
        }
      >
        <AgentFormFields
          ref={nameInputRef}
          defaultValues={initialValues.fields}
          icon={autoAvatar.displayIcon}
          iconAriaLabel={t(($) => $['roster.duplicateForm.changeIcon'], {
            ns: 'agentRoster',
            name: initialValues.sourceName,
          })}
          onIconChange={autoAvatar.selectManualIcon}
          autoAvatarAction={autoAvatarAction}
        />
        <DialogFooter>
          <DialogClose disabled={busy} render={<Button type="button" className="min-w-18" />}>
            {tCommon(($) => $['operation.cancel'])}
          </DialogClose>
          <Button type="submit" variant="primary" className="min-w-18" loading={busy}>
            {tCommon(($) => $['operation.duplicate'])}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}

export function DuplicateAgentDialogContent({
  agent,
  pending,
  onPreparingChange,
  onSubmit,
}: DuplicateAgentDialogContentProps) {
  const nameInputRef = useRef<HTMLInputElement>(null)

  return (
    <DialogContent initialFocus={nameInputRef} className="w-130">
      <DuplicateAgentFormSession
        agent={agent}
        nameInputRef={nameInputRef}
        pending={pending}
        onPreparingChange={onPreparingChange}
        onSubmit={onSubmit}
      />
    </DialogContent>
  )
}
