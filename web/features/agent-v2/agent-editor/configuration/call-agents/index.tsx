'use client'

import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AgentCallConfiguration, CallAgentDetailsTarget } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import {
  createPopoverHandle,
  Popover,
  PopoverContent,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ConnectExternalAgentDialog } from '@/features/agent-v2/roster/components/connect-external-agent'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { ConfigureSectionEmpty } from '../common/empty'
import { ConfigureSection } from '../common/section'
import { CallAgentDetailsDialogContent } from './details-dialog'
import { CallAgentPicker } from './picker'
import { CallAgentRow } from './row'

export function AgentCallAgents({
  agentId,
  candidates,
  canReadReferences,
  onAdd,
  onRemove,
  onReplace,
}: AgentCallConfiguration & { agentId: string }) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'common'])
  const labelId = useId()
  const addButtonRef = useRef<HTMLButtonElement>(null)
  const inFlightRef = useRef(false)
  const focusAddOnCloseRef = useRef(false)
  const connectRequestRef = useRef<{ replace?: AgentCallCandidateRef; waitingForPicker: boolean }>(
    undefined,
  )
  const [picker] = useState(() => createPopoverHandle<AgentCallCandidateRef>())
  const [connectDialog] = useState(() => createDialogHandle())
  const [detailsDialog] = useState(() => createDialogHandle<CallAgentDetailsTarget>())
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pendingTargetId, setPendingTargetId] = useState<string>()
  const [error, setError] = useState<string>()
  const describeError = useRequestErrorDescriber()
  const references = useQuery(
    consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryOptions({
      input:
        canReadReferences && candidates.length > 0 ? { params: { agent_id: agentId } } : skipToken,
      meta: { errorToast: false },
    }),
  )
  const referencesByTarget = new Map(
    references.data?.items.map((item) => [`${item.target.kind}:${item.target.id}`, item]),
  )
  const description = t(($) => $['agentDetail.configure.callAgents.description'])
  const pending = pendingTargetId !== undefined

  async function runChange(targetId: string, change: () => Promise<unknown>) {
    if (inFlightRef.current) return false
    inFlightRef.current = true
    setError(undefined)
    setPendingTargetId(targetId)
    const fallback = t(($) => $['api.actionFailed'], { ns: 'common' })
    try {
      const result = await change()
      if (result !== false) return true
      setError(fallback)
      return false
    } catch (failure) {
      setError(describeError(failure, fallback))
      return false
    } finally {
      inFlightRef.current = false
      setPendingTargetId(undefined)
    }
  }

  async function selectTarget(target: CallTargetIdentity, replace?: AgentCallCandidateRef) {
    const change = replace
      ? onReplace && (() => onReplace(replace, target))
      : onAdd && (() => onAdd(target))
    if (!change || !(await runChange(target.id, change))) return

    focusAddOnCloseRef.current = replace !== undefined
    picker.close()
  }

  function removeTarget(target: AgentCallCandidateRef, trigger: HTMLButtonElement) {
    if (!onRemove) return
    void runChange(target.agent_id, () => onRemove(target)).then((removed) => {
      if (
        removed &&
        (document.activeElement === trigger || document.activeElement === document.body)
      )
        addButtonRef.current?.focus()
    })
  }

  return (
    <>
      <Dialog handle={detailsDialog}>
        {({ payload }) =>
          payload && <CallAgentDetailsDialogContent parentAgentId={agentId} target={payload} />
        }
      </Dialog>
      <Popover
        handle={picker}
        onOpenChange={(open) => {
          if (open) {
            connectRequestRef.current = undefined
            focusAddOnCloseRef.current = false
            setError(undefined)
          }
          setPickerOpen(open)
        }}
        onOpenChangeComplete={(open) => {
          const request = connectRequestRef.current
          if (open || !request?.waitingForPicker) return

          request.waitingForPicker = false
          connectDialog.open(null)
        }}
      >
        {({ payload }) => (
          <PopoverContent
            align="end"
            className="w-100 max-w-[calc(100vw-1rem)] overflow-hidden backdrop-blur-[5px]"
            initialFocus={(interaction) => interaction === 'keyboard' || interaction === 'touch'}
            finalFocus={() => {
              if (connectRequestRef.current) return false
              return focusAddOnCloseRef.current ? addButtonRef.current : true
            }}
          >
            <PopoverTitle className="sr-only">
              {t(($) => $['roster.nodeSelector.dialogLabel'], { ns: 'agentRoster' })}
            </PopoverTitle>
            <CallAgentPicker
              agentId={agentId}
              candidates={candidates}
              pending={pending}
              pendingTargetId={pendingTargetId}
              error={pickerOpen ? error : undefined}
              onSelect={(target) => void selectTarget(target, payload)}
              onConnectExternal={() => {
                connectRequestRef.current = { replace: payload, waitingForPicker: true }
                picker.close()
              }}
            />
          </PopoverContent>
        )}
      </Popover>
      {onAdd && (
        <ConnectExternalAgentDialog
          handle={connectDialog}
          finalFocus={addButtonRef}
          onConnected={(id) => {
            const replace = connectRequestRef.current?.replace
            connectRequestRef.current = undefined
            void selectTarget({ kind: 'external', id }, replace)
          }}
        />
      )}
      <ConfigureSection
        label={t(($) => $['agentDetail.configure.callAgents.title'])}
        labelId={labelId}
        tip={description}
        actions={
          onAdd && (
            <PopoverTrigger
              handle={picker}
              render={
                <Button
                  ref={addButtonRef}
                  variant="ghost"
                  size="small"
                  disabled={pending}
                  focusableWhenDisabled
                  className="shrink-0 px-1.5 text-text-tertiary"
                />
              }
            >
              <span aria-hidden className="i-ri-add-line size-3.5 shrink-0" />
              <span className="px-0.75">{t(($) => $['agentDetail.configure.callAgents.add'])}</span>
            </PopoverTrigger>
          )
        }
      >
        {candidates.length > 0 ? (
          <>
            <p className="pb-1 system-xs-regular text-text-tertiary">{description}</p>
            <ul className="mt-1 flex flex-col gap-1">
              {candidates.map((target) => (
                <CallAgentRow
                  key={`${target.kind}:${target.agent_id}`}
                  target={target}
                  reference={referencesByTarget.get(`${target.kind}:${target.agent_id}`)}
                  picker={onReplace ? picker : undefined}
                  detailsDialog={detailsDialog}
                  disabled={pending}
                  onRemove={onRemove ? removeTarget : undefined}
                />
              ))}
            </ul>
          </>
        ) : (
          <ConfigureSectionEmpty
            title={t(($) => $['agentDetail.configure.callAgents.empty.title'])}
            description={description}
          />
        )}
        {references.isError && !references.data && (
          <div className="mt-1 flex items-center gap-2">
            <p role="status" className="system-xs-regular text-text-tertiary">
              {t(($) => $['roster.loadingError'], { ns: 'agentRoster' })}
            </p>
            <Button variant="ghost" size="small" onClick={() => void references.refetch()}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        )}
        {!pickerOpen && error && (
          <p role="alert" className="mt-1 system-xs-regular text-text-destructive">
            {error}
          </p>
        )}
      </ConfigureSection>
    </>
  )
}
