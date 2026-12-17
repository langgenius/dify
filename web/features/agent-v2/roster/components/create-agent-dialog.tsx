'use client'
import type { AgentAppCreatePayload } from '@dify/contracts/api/console/agent/types.gen'
import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { Ref } from 'react'
import type { AgentFormValues } from './agent-form'
import type { ResolvedAutoAvatarPayload } from '@/app/components/base/auto-avatar/use-auto-avatar'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Form } from '@langgenius/dify-ui/form'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentScope } from '@/features/agent-v2/analytics'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { getAgentDetailPath } from '../../agent-detail/routes'
import {
  defaultAgentIcon,
  readAgentFormValues,
  toAgentIconFields,
  useAgentFormAutoAvatar,
} from './agent-form'
import { AgentFormFields } from './agent-form-fields'

type CreateAgentDialogProps = Pick<DialogProps, 'open' | 'onOpenChange'>

type CreateAgentFormSessionProps = {
  nameInputRef: Ref<HTMLInputElement>
  pending: boolean
  onPreparingChange: (preparing: boolean) => void
  onSubmit: (formValues: AgentFormValues, icon: ResolvedAutoAvatarPayload) => void
}

const createAgentDefaultValues = {
  description: '',
  name: '',
  role: '',
} satisfies AgentFormValues

function CreateAgentFormSession({
  nameInputRef,
  pending,
  onPreparingChange,
  onSubmit,
}: CreateAgentFormSessionProps) {
  const { t } = useTranslation(['agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const [fields, setFields] = useState<AgentFormValues>(createAgentDefaultValues)
  const { autoAvatar, autoAvatarAction, busy, submitWithIcon } = useAgentFormAutoAvatar({
    defaultAuto: true,
    initialIcon: defaultAgentIcon,
    fields,
    pending,
    onPreparingChange,
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['roster.createDialog.title'], { ns: 'agentRoster' })}</DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $['roster.createDialog.description'], { ns: 'agentRoster' })}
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
          submitWithIcon(formValues, (resolvedIcon) => onSubmit(formValues, resolvedIcon))
        }
      >
        <AgentFormFields
          ref={nameInputRef}
          defaultValues={createAgentDefaultValues}
          icon={autoAvatar.displayIcon}
          iconAriaLabel={t(($) => $['roster.createForm.changeIcon'], { ns: 'agentRoster' })}
          onIconChange={autoAvatar.selectManualIcon}
          autoAvatarAction={autoAvatarAction}
        />
        <DialogFooter>
          <DialogClose disabled={busy} render={<Button className="min-w-18" />}>
            {tCommon(($) => $['operation.cancel'])}
          </DialogClose>
          <Button type="submit" variant="primary" className="min-w-18" loading={busy}>
            {tCommon(($) => $['operation.create'])}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}

export function CreateAgentDialog({ open, onOpenChange }: CreateAgentDialogProps) {
  const router = useRouter()
  const actionsRef = useRef<DialogActions>(null)
  const nameInputRef = useRef<HTMLInputElement>(null)
  const preparingRef = useRef(false)
  const mutatingRef = useRef(false)
  const [isPreparingIcon, setIsPreparingIcon] = useState(false)
  const createAgentMutation = useMutation(consoleQuery.agent.post.mutationOptions())
  const isPending = isPreparingIcon || createAgentMutation.isPending

  const handlePreparingChange = useCallback((preparing: boolean) => {
    preparingRef.current = preparing
    setIsPreparingIcon(preparing)
  }, [])

  const handleSubmit = (formValues: AgentFormValues, resolvedIcon: ResolvedAutoAvatarPayload) => {
    if (mutatingRef.current || createAgentMutation.isPending) return
    mutatingRef.current = true

    const body = {
      name: formValues.name.trim(),
      description: formValues.description.trim(),
      role: formValues.role.trim(),
      ...toAgentIconFields(resolvedIcon),
    } satisfies AgentAppCreatePayload

    createAgentMutation.mutate(
      {
        body,
      },
      {
        onSuccess: (createdAgent) => {
          trackCreateApp({
            source: 'studio_blank',
            appMode: 'agent-v2',
            agentScope: AgentScope.Global,
          })
          actionsRef.current?.close()
          router.push(getAgentDetailPath(createdAgent.id, 'configure'))
        },
        onSettled: () => {
          mutatingRef.current = false
        },
      },
    )
  }

  return (
    <Dialog
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (
          !nextOpen &&
          details.reason !== 'imperative-action' &&
          (preparingRef.current || isPending)
        ) {
          details.cancel()
          return
        }
        onOpenChange?.(nextOpen, details)
      }}
      disablePointerDismissal
    >
      <DialogContent initialFocus={nameInputRef} className="w-130">
        <CreateAgentFormSession
          nameInputRef={nameInputRef}
          pending={isPending}
          onPreparingChange={handlePreparingChange}
          onSubmit={handleSubmit}
        />
      </DialogContent>
    </Dialog>
  )
}
