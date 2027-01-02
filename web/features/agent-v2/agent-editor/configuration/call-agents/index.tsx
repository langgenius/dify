import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AgentCallConfiguration, CallAgentDetailsTarget } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import {
  createPopoverHandle,
  Popover,
  PopoverContent,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { Switch } from '@langgenius/dify-ui/switch'
import { lazy, Suspense, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ConnectExternalAgentDialog } from '@/features/agent-v2/roster/components/connect-external-agent'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { ConfigureSectionEmpty } from '../common/empty'
import { ConfigureSection } from '../common/section'
import { CallAgentPicker } from './picker'
import { useCallAgentReferences } from './queries'
import { CallAgentRow } from './row'

const CallAgentDetailsDialogContent = lazy(() =>
  import('./details-dialog').then(({ CallAgentDetailsDialogContent }) => ({
    default: CallAgentDetailsDialogContent,
  })),
)

type PendingChange =
  | { type: 'select'; targetId: string }
  | { type: 'remove'; target: AgentCallCandidateRef }
  | { type: 'temporary' }

export function AgentCallAgents({
  agentId,
  candidates,
  canReadReferences,
  allowTemporaryAgents = false,
  onAdd,
  onRemove,
  onReplace,
  onSetAllowTemporaryAgents,
}: AgentCallConfiguration & { agentId: string }) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'common'])
  const labelId = useId()
  const temporaryAgentsLabelId = useId()
  const addButtonRef = useRef<HTMLButtonElement>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const inFlightRef = useRef(false)
  const focusAddOnCloseRef = useRef(false)
  const connectRequestRef = useRef<{ replace?: AgentCallCandidateRef; waitingForPicker: boolean }>(
    undefined,
  )
  const [picker] = useState(() => createPopoverHandle<AgentCallCandidateRef>())
  const [connectDialog] = useState(() => createDialogHandle())
  const [detailsDialog] = useState(() => createDialogHandle<CallAgentDetailsTarget>())
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pendingChange, setPendingChange] = useState<PendingChange>()
  const [error, setError] = useState<string>()
  const describeError = useRequestErrorDescriber()
  const references = useCallAgentReferences(
    canReadReferences && candidates.length > 0 ? agentId : undefined,
  )
  const showReferenceError =
    references.isError || (references.isPending && references.isFetchedAfterMount)
  const referencesByTarget = new Map(
    references.data?.items.map((item) => [`${item.target.kind}:${item.target.id}`, item]),
  )
  const description = t(($) => $['agentDetail.configure.callAgents.description'])
  const pending = pendingChange !== undefined
  const removing = pendingChange?.type === 'remove' ? pendingChange.target : undefined
  const savingTemporary = pendingChange?.type === 'temporary'

  async function runChange(action: PendingChange, change: () => Promise<unknown>) {
    if (inFlightRef.current) return false
    inFlightRef.current = true
    setError(undefined)
    setPendingChange(action)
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
      setPendingChange(undefined)
    }
  }

  async function selectTarget(target: CallTargetIdentity, replace?: AgentCallCandidateRef) {
    const change = replace
      ? onReplace && (() => onReplace(replace, target))
      : onAdd && (() => onAdd(target))
    if (!change || !(await runChange({ type: 'select', targetId: target.id }, change))) return

    focusAddOnCloseRef.current = replace !== undefined
    picker.close()
  }

  function removeTarget(target: AgentCallCandidateRef, trigger: HTMLButtonElement) {
    if (!onRemove) return
    void runChange({ type: 'remove', target }, () => onRemove(target)).then((removed) => {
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
          payload && (
            <Suspense fallback={null}>
              <CallAgentDetailsDialogContent parentAgentId={agentId} target={payload} />
            </Suspense>
          )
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
            sideOffset={4}
            className="w-100 max-w-[calc(100vw-1rem)] overflow-hidden backdrop-blur-[5px]"
            initialFocus={searchInputRef}
            finalFocus={() => {
              if (connectRequestRef.current) return false
              return focusAddOnCloseRef.current ? addButtonRef.current : true
            }}
          >
            <PopoverTitle className="sr-only">
              {t(($) => $['roster.nodeSelector.dialogLabel'], { ns: 'agentRoster' })}
            </PopoverTitle>
            <CallAgentPicker
              variant="configure"
              agentId={agentId}
              searchInputRef={searchInputRef}
              addedAgentIds={new Set(candidates.map((candidate) => candidate.agent_id))}
              pending={pending}
              pendingTargetId={
                pendingChange?.type === 'select' ? pendingChange.targetId : undefined
              }
              error={pickerOpen ? error : undefined}
              onSelect={({ target }) => void selectTarget(target, payload)}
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
                  size="sm"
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
        <p className="pb-1 system-xs-regular text-text-tertiary">{description}</p>
        {candidates.length > 0 ? (
          <ul className="mt-1 flex flex-col gap-1">
            {candidates.map((target) => (
              <CallAgentRow
                key={`${target.kind}:${target.agent_id}`}
                target={target}
                reference={referencesByTarget.get(`${target.kind}:${target.agent_id}`)}
                picker={onReplace ? picker : undefined}
                detailsDialog={detailsDialog}
                disabled={pending}
                removing={removing?.kind === target.kind && removing.agent_id === target.agent_id}
                onRemove={onRemove ? removeTarget : undefined}
              />
            ))}
          </ul>
        ) : (
          <ConfigureSectionEmpty
            className="mt-2 rounded-[10px]"
            title={t(($) => $['agentDetail.configure.callAgents.empty.title'])}
            description={t(($) => $['agentDetail.configure.callAgents.empty.description'])}
          />
        )}
        {showReferenceError && (
          <div className="mt-1 flex items-center gap-2">
            <p role="status" className="system-xs-regular text-text-tertiary">
              {t(($) => $['roster.loadingError'], { ns: 'agentRoster' })}
            </p>
            <Button
              variant="ghost"
              size="sm"
              loading={references.isFetching}
              onClick={() => void references.refetch()}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        )}
      </ConfigureSection>
      <Field name="allow_temporary_agents" className="pt-1 pb-2">
        <div className="flex items-start gap-3">
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <div className="flex items-center gap-1">
              <FieldLabel id={temporaryAgentsLabelId} className="min-w-0 py-0">
                {t(($) => $['agentDetail.configure.callAgents.temporaryAgents.title'])}
              </FieldLabel>
              <Infotip>
                <InfotipTrigger aria-labelledby={temporaryAgentsLabelId} size="sm" />
                <InfotipContent aria-labelledby={temporaryAgentsLabelId} className="max-w-60">
                  {t(($) => $['agentDetail.configure.callAgents.temporaryAgents.tip'])}
                </InfotipContent>
              </Infotip>
            </div>
            <FieldDescription className="py-0 system-xs-regular">
              {t(($) => $['agentDetail.configure.callAgents.temporaryAgents.description'])}
            </FieldDescription>
          </div>
          <Switch
            checked={allowTemporaryAgents}
            disabled={!onSetAllowTemporaryAgents || (pending && !savingTemporary)}
            loading={savingTemporary}
            onCheckedChange={
              onSetAllowTemporaryAgents
                ? (checked) =>
                    void runChange({ type: 'temporary' }, () => onSetAllowTemporaryAgents(checked))
                : undefined
            }
          />
        </div>
      </Field>
      {!pickerOpen && error && (
        <p role="alert" className="system-xs-regular text-text-destructive">
          {error}
        </p>
      )}
    </>
  )
}
