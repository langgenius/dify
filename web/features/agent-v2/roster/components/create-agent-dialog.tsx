import type { AgentAppCreatePayload } from '@dify/contracts/api/console/agent/types.gen'
import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { InfiniteData } from '@tanstack/react-query'
import type { Ref } from 'react'
import type { AgentFormValues, AgentIconSelection } from './agent-form'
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
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import {
  extractUsedAgentFaceIds,
  pickAntiCollisionAgentFace,
} from '@/app/components/base/agent-faces/selection'
import { AgentScope } from '@/features/agent-v2/analytics'
import { consoleQuery } from '@/service/console'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { getAgentDetailPath } from '../../agent-detail/routes'
import { AgentFormFields } from './agent-form-fields'

type CreateAgentDialogProps = Pick<DialogProps, 'handle' | 'open' | 'onOpenChange'>

type CreateAgentFormSessionProps = {
  nameInputRef: Ref<HTMLInputElement>
  pending: boolean
  onSubmit: (formValues: AgentFormValues, agentIcon: AgentIconSelection) => void
}

const createAgentDefaultValues = {
  description: '',
  name: '',
  role: '',
} satisfies AgentFormValues

type CachedAgentIconRecord = {
  icon?: string | null
  icon_background?: string | null
}

type CachedAgentListPage = {
  data?: readonly CachedAgentIconRecord[]
}

function CreateAgentFormSession({ nameInputRef, pending, onSubmit }: CreateAgentFormSessionProps) {
  const { t } = useTranslation(['agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const queryClient = useQueryClient()
  const [initialFaceContext] = useState(() => {
    const cachedLists = queryClient.getQueriesData<
      InfiniteData<CachedAgentListPage> | CachedAgentListPage
    >({
      queryKey: consoleQuery.agent.get.key(),
    })
    const cachedAgents = cachedLists.flatMap(([, entry]) => {
      if (!entry || typeof entry !== 'object') return []
      if ('pages' in entry && Array.isArray(entry.pages)) {
        return entry.pages.flatMap((page) => (Array.isArray(page?.data) ? page.data : []))
      }
      return 'data' in entry && Array.isArray(entry.data) ? entry.data : []
    })
    const { usedFaceIds, recentAccents } = extractUsedAgentFaceIds(cachedAgents)
    const picked = pickAntiCollisionAgentFace({ usedFaceIds, recentAccents })
    return {
      usedFaceIds,
      icon: {
        type: 'emoji',
        icon: picked.icon,
        background: picked.background,
      } satisfies AgentIconSelection,
    }
  })
  const [agentIcon, setAgentIcon] = useState<AgentIconSelection>(initialFaceContext.icon)

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['roster.createDialog.title'], { ns: 'agentRoster' })}</DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $['roster.createDialog.description'], { ns: 'agentRoster' })}
        </DialogDescription>
        <DialogHeaderCloseButton
          aria-label={tCommon(($) => $['operation.close'])}
          disabled={pending}
        />
      </DialogHeader>
      <Form<AgentFormValues>
        className="contents"
        onFormSubmit={(formValues) => onSubmit(formValues, agentIcon)}
      >
        <AgentFormFields
          ref={nameInputRef}
          defaultValues={createAgentDefaultValues}
          icon={agentIcon}
          iconAriaLabel={t(($) => $['roster.createForm.changeIcon'], { ns: 'agentRoster' })}
          usedFaceIds={initialFaceContext.usedFaceIds}
          onIconChange={setAgentIcon}
        />
        <DialogFooter>
          <DialogClose disabled={pending} render={<Button className="min-w-18" />}>
            {tCommon(($) => $['operation.cancel'])}
          </DialogClose>
          <Button type="submit" variant="primary" className="min-w-18" loading={pending}>
            {tCommon(($) => $['operation.create'])}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}

export function CreateAgentDialog({ handle, open, onOpenChange }: CreateAgentDialogProps) {
  const navigate = useNavigate()
  const actionsRef = useRef<DialogActions>(null)
  const nameInputRef = useRef<HTMLInputElement>(null)
  const createAgentMutation = useMutation(consoleQuery.agent.post.mutationOptions())

  const handleSubmit = (formValues: AgentFormValues, agentIcon: AgentIconSelection) => {
    if (createAgentMutation.isPending) return

    const body = {
      name: formValues.name.trim(),
      description: formValues.description.trim(),
      role: formValues.role.trim(),
      icon_type: agentIcon.type,
      icon: agentIcon.type === 'image' ? agentIcon.fileId : agentIcon.icon,
      icon_background: agentIcon.type === 'emoji' ? agentIcon.background : undefined,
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
          void navigate(getAgentDetailPath(createdAgent.id, 'configure'))
        },
      },
    )
  }

  return (
    <Dialog
      handle={handle}
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && createAgentMutation.isPending) {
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
          pending={createAgentMutation.isPending}
          onSubmit={handleSubmit}
        />
      </DialogContent>
    </Dialog>
  )
}
