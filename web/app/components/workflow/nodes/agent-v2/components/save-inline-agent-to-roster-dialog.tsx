'use client'

import type {
  AgentComposerAgentResponse,
  WorkflowAgentComposerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { Ref } from 'react'
import type { ResolvedAutoAvatarPayload } from '@/app/components/base/auto-avatar/use-auto-avatar'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type { AgentFormValues } from '@/features/agent-v2/roster/components/agent-form'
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
import {
  createAgentIconSelection,
  readAgentFormValues,
  toAgentIconFields,
  useAgentFormAutoAvatar,
} from '@/features/agent-v2/roster/components/agent-form'
import { AgentFormFields } from '@/features/agent-v2/roster/components/agent-form-fields'
import { consoleQuery } from '@/service/console'

type SaveInlineAgentToRosterDialogProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>> & {
  resource: Extract<EditorResource, { kind: 'app' | 'snippet' }>
  initialAgent: AgentComposerAgentResponse
  nodeId: string
  expectedConfigRevision?: string
  onSaved: (agentId: string) => void
}

type SaveInlineAgentToRosterFormSessionProps = {
  initialAgent: AgentComposerAgentResponse
  nameInputRef: Ref<HTMLInputElement>
  pending: boolean
  onPreparingChange: (preparing: boolean) => void
  onSubmit: (formValues: AgentFormValues, icon: ResolvedAutoAvatarPayload) => void
}

function SaveInlineAgentToRosterFormSession({
  initialAgent,
  nameInputRef,
  pending,
  onPreparingChange,
  onSubmit,
}: SaveInlineAgentToRosterFormSessionProps) {
  const { t } = useTranslation(['agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const [initialValues] = useState(() => ({
    fields: {
      description: initialAgent.description ?? '',
      name: '',
      role: initialAgent.role ?? '',
    } satisfies AgentFormValues,
    icon: createAgentIconSelection(initialAgent),
  }))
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
          {t(($) => $['roster.saveToRosterDialog.title'], { ns: 'agentRoster' })}
        </DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $['roster.saveToRosterDialog.description'], { ns: 'agentRoster' })}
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
          defaultValues={initialValues.fields}
          icon={autoAvatar.displayIcon}
          iconAriaLabel={t(($) => $['roster.saveToRosterForm.changeIcon'], { ns: 'agentRoster' })}
          onIconChange={autoAvatar.selectManualIcon}
          autoAvatarAction={autoAvatarAction}
        />
        <DialogFooter>
          <DialogClose disabled={busy} render={<Button type="button" className="min-w-18" />}>
            {tCommon(($) => $['operation.cancel'])}
          </DialogClose>
          <Button type="submit" variant="primary" className="min-w-18" loading={busy}>
            {tCommon(($) => $['operation.save'])}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}

export function SaveInlineAgentToRosterDialog({
  resource,
  initialAgent,
  nodeId,
  expectedConfigRevision,
  open,
  onOpenChange,
  onSaved,
}: SaveInlineAgentToRosterDialogProps) {
  const nameInputRef = useRef<HTMLInputElement>(null)
  const actionsRef = useRef<DialogActions>(null)
  const preparingRef = useRef(false)
  const [isPreparingIcon, setIsPreparingIcon] = useState(false)
  const appSaveToRosterMutation = useMutation(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post.mutationOptions(),
  )
  const snippetSaveToRosterMutation = useMutation(
    consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post.mutationOptions(),
  )
  const isSavingToRoster =
    appSaveToRosterMutation.isPending || snippetSaveToRosterMutation.isPending
  const isBusy = isPreparingIcon || isSavingToRoster

  const handlePreparingChange = useCallback((preparing: boolean) => {
    preparingRef.current = preparing
    setIsPreparingIcon(preparing)
  }, [])

  const handleSubmit = (formValues: AgentFormValues, icon: ResolvedAutoAvatarPayload) => {
    if (isSavingToRoster) return

    const body = {
      variant: 'workflow' as const,
      save_strategy: 'save_to_roster' as const,
      expected_config_revision: expectedConfigRevision,
      new_agent_name: formValues.name.trim(),
      description: formValues.description.trim(),
      role: formValues.role.trim(),
      ...toAgentIconFields(icon),
    }
    const options = {
      onSuccess: (composerState: WorkflowAgentComposerResponse) => {
        const binding = composerState.binding
        if (binding?.binding_type !== 'roster_agent' || !binding.agent_id) return

        onSaved(binding.agent_id)
        actionsRef.current?.close()
      },
    }

    if (resource.kind === 'snippet') {
      snippetSaveToRosterMutation.mutate(
        {
          params: {
            snippet_id: resource.snippetId,
            node_id: nodeId,
          },
          body,
        },
        options,
      )
      return
    }

    if (resource.kind === 'app') {
      appSaveToRosterMutation.mutate(
        {
          params: {
            app_id: resource.appId,
            node_id: nodeId,
          },
          body,
        },
        options,
      )
    }
  }

  return (
    <Dialog
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (
          !nextOpen &&
          details.reason !== 'imperative-action' &&
          (preparingRef.current || isBusy)
        ) {
          details.cancel()
          return
        }
        onOpenChange(nextOpen, details)
      }}
      disablePointerDismissal
    >
      <DialogContent initialFocus={nameInputRef} className="w-130">
        <SaveInlineAgentToRosterFormSession
          initialAgent={initialAgent}
          nameInputRef={nameInputRef}
          pending={isBusy}
          onPreparingChange={handlePreparingChange}
          onSubmit={handleSubmit}
        />
      </DialogContent>
    </Dialog>
  )
}
