import type { AgentFormSource } from '../agent-form'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { useRef } from 'react'
import { consoleQuery } from '@/service/console'
import { DuplicateAgentDialogContent } from '../duplicate-agent-dialog'
import { EditAgentDialogContent } from '../edit-agent-dialog'

type AgentDialogHarnessProps = {
  agent: AgentFormSource
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function EditAgentDialog({ agent, open, onOpenChange }: AgentDialogHarnessProps) {
  const agentUpdate = useMutation(consoleQuery.agent.byAgentId.put.mutationOptions())
  const preparingRef = useRef(false)

  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen, details) => {
        if (
          !nextOpen &&
          details.reason !== 'imperative-action' &&
          (agentUpdate.isPending || preparingRef.current)
        )
          details.cancel()
        else onOpenChange(nextOpen)
      }}
    >
      <EditAgentDialogContent
        agent={agent}
        pending={agentUpdate.isPending}
        onPreparingChange={(preparing) => {
          preparingRef.current = preparing
        }}
        onSubmit={(body) =>
          agentUpdate.mutate(
            { params: { agent_id: agent.id }, body },
            { onSuccess: () => onOpenChange(false) },
          )
        }
      />
    </Dialog>
  )
}

export function DuplicateAgentDialog({ agent, open, onOpenChange }: AgentDialogHarnessProps) {
  const agentCopy = useMutation(consoleQuery.agent.byAgentId.copy.post.mutationOptions())
  const preparingRef = useRef(false)

  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen, details) => {
        if (
          !nextOpen &&
          details.reason !== 'imperative-action' &&
          (agentCopy.isPending || preparingRef.current)
        )
          details.cancel()
        else onOpenChange(nextOpen)
      }}
    >
      <DuplicateAgentDialogContent
        agent={agent}
        pending={agentCopy.isPending}
        onPreparingChange={(preparing) => {
          preparingRef.current = preparing
        }}
        onSubmit={(body) =>
          agentCopy.mutate(
            { params: { agent_id: agent.id }, body },
            { onSuccess: () => onOpenChange(false) },
          )
        }
      />
    </Dialog>
  )
}
