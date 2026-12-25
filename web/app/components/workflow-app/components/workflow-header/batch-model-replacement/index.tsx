import type { ReplacementModel } from './plan'
import type { ModelSelectorValue } from '@/app/components/header/account-setting/model-provider-page/model-selector/types'
import type { Node } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { useQuery } from '@tanstack/react-query'
import isDeepEqual from 'fast-deep-equal'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNodes } from 'reactflow'
import {
  ModelStatusEnum,
  ModelTypeEnum,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { getCurrentProviderAndModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { ModelSelector } from '@/app/components/header/account-setting/model-provider-page/model-selector'
import { modelParameterRulesQueryOptions } from '@/app/components/header/account-setting/model-provider-page/utils'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useNodesReadOnly } from '@/app/components/workflow/hooks/use-workflow'
import {
  useWorkflowHistory,
  WorkflowHistoryEvent,
} from '@/app/components/workflow/hooks/use-workflow-history'
import { consoleQuery } from '@/service/console'
import { getBatchModelCandidates, planBatchModelReplacement } from './plan'

const getModelMode = (mode: unknown) =>
  mode === 'chat' || mode === 'completion' ? mode : undefined

function BatchModelReplacementForm({ onApplied }: { onApplied: () => void }) {
  const { t } = useTranslation(['workflow', 'common'])
  const targetLabelId = useId()
  const selectAllLabelId = useId()
  const nodes = useNodes<Node['data']>()
  const candidates = getBatchModelCandidates(nodes)
  const [selection, setSelection] = useState<ReadonlySet<string>>(() => new Set())
  const [modelValue, setModelValue] = useState<ModelSelectorValue>()
  const [applyError, setApplyError] = useState<'unavailable' | 'changed'>()
  const { nodesReadOnly, getNodesReadOnly } = useNodesReadOnly()
  const workflow = useCollaborativeWorkflow()
  const { saveStateToHistory } = useWorkflowHistory()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()

  const models = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textGeneration } },
      select: (response) => response.data,
    }),
  )
  const modelList = models.data ?? []
  const { currentProvider, currentModel } = getCurrentProviderAndModel(modelList, modelValue)
  const mode = getModelMode(currentModel?.model_properties.mode)
  const target: ReplacementModel | undefined =
    currentProvider && currentModel?.status === ModelStatusEnum.active && mode
      ? {
          provider: currentProvider.provider,
          name: currentModel.model,
          mode,
          features: currentModel.features,
        }
      : undefined
  const rules = useQuery({
    ...modelParameterRulesQueryOptions({ provider: target?.provider, model: target?.name }),
    meta: { errorToast: false },
  })
  const selectedCount = candidates.filter((candidate) => selection.has(candidate.id)).length
  const plan =
    target && rules.data && planBatchModelReplacement(nodes, selection, target, rules.data.data)
  const replacements = plan ? plan.replacements.size : 0
  const allSelected = candidates.length > 0 && candidates.length === selectedCount
  const failedQuery = models.isError ? models : target && rules.isError ? rules : undefined

  const handleApply = () => {
    if (!target || !rules.data || !plan || !replacements || failedQuery || getNodesReadOnly())
      return

    const { nodes: latestNodes, setNodes } = workflow.getState()
    const latestPlan = planBatchModelReplacement(latestNodes, selection, target, rules.data.data)
    const selectedCandidates = (source: readonly Node[]) =>
      getBatchModelCandidates(source).filter((candidate) => selection.has(candidate.id))
    if (
      !isDeepEqual(selectedCandidates(nodes), selectedCandidates(latestNodes)) ||
      !isDeepEqual([...plan.replacements], [...latestPlan.replacements]) ||
      !isDeepEqual([...plan.skipped], [...latestPlan.skipped])
    ) {
      setApplyError('changed')
      return
    }

    const nextNodes = latestNodes.map((node) => {
      const replacement = latestPlan.replacements.get(node.id)
      return replacement ? { ...node, data: { ...node.data, model: replacement.model } } : node
    })
    if (!setNodes(nextNodes, true, 'nodes:batch-model-replacement')) {
      setApplyError('unavailable')
      return
    }

    saveStateToHistory(WorkflowHistoryEvent.NodeChange)
    void handleSyncWorkflowDraft()
    onApplied()
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        handleApply()
      }}
    >
      <DialogHeader>
        <DialogTitle>{t(($) => $['batchModelReplacement.title'])}</DialogTitle>
        <DialogDescription>{t(($) => $['batchModelReplacement.description'])}</DialogDescription>
      </DialogHeader>
      <DialogBody className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <span id={targetLabelId} className="system-sm-medium text-text-primary">
            {t(($) => $['batchModelReplacement.targetModel'])}
          </span>
          <ModelSelector
            ariaLabelledBy={targetLabelId}
            className="w-full"
            disabled={nodesReadOnly}
            loading={models.isPending}
            modelPredicate={(_, model) => !!getModelMode(model.model_properties.mode)}
            models={modelList}
            onValueChange={(value) => {
              setApplyError(undefined)
              setModelValue(value)
            }}
            value={modelValue}
          />
          {failedQuery && (
            <div className="flex items-center gap-2">
              <p role="alert" className="system-sm-regular text-text-destructive">
                {t(($) => $['batchModelReplacement.loadFailed'])}
              </p>
              <Button size="small" type="button" onClick={() => void failedQuery.refetch()}>
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </div>
          )}
        </div>
        <Fieldset disabled={nodesReadOnly} className="min-w-0">
          <FieldsetLegend className="mb-2 system-sm-medium text-text-primary">
            {t(($) => $['batchModelReplacement.nodes'])}
          </FieldsetLegend>
          {candidates.length === 0 ? (
            <p className="system-sm-regular text-text-tertiary">
              {t(($) => $['batchModelReplacement.empty'])}
            </p>
          ) : (
            <>
              <label className="mb-2 flex items-center gap-2">
                <Checkbox
                  aria-labelledby={selectAllLabelId}
                  checked={allSelected}
                  indeterminate={selectedCount > 0 && !allSelected}
                  onCheckedChange={(checked) => {
                    setApplyError(undefined)
                    setSelection(checked ? new Set(candidates.map(({ id }) => id)) : new Set())
                  }}
                />
                <span id={selectAllLabelId} className="system-sm-medium text-text-primary">
                  {t(($) => $['operation.selectAll'], { ns: 'common' })}
                </span>
              </label>
              <ul className="max-h-64 divide-y divide-divider-subtle overflow-y-auto rounded-lg border border-divider-subtle">
                {candidates.map(({ id, title, model }) => {
                  const skipped = plan && plan.skipped.get(id)
                  const removed = plan && plan.replacements.get(id)?.removedParameters
                  return (
                    <li key={id} className="px-3 py-2">
                      <label className="flex gap-2">
                        <Checkbox
                          aria-labelledby={`${selectAllLabelId}-${id}`}
                          checked={selection.has(id)}
                          className="mt-0.5"
                          onCheckedChange={(checked) => {
                            setApplyError(undefined)
                            setSelection((current) => {
                              const next = new Set(current)
                              if (checked) next.add(id)
                              else next.delete(id)
                              return next
                            })
                          }}
                        />
                        <span className="min-w-0 break-words">
                          <span
                            id={`${selectAllLabelId}-${id}`}
                            className="block system-sm-medium text-text-primary"
                          >
                            {title}
                          </span>
                          <span className="block system-xs-regular text-text-tertiary" dir="auto">
                            {model.name} · {model.provider}
                          </span>
                          {skipped && (
                            <span className="block system-xs-regular text-text-warning">
                              {t(($) => $[`batchModelReplacement.skip.${skipped}`])}
                            </span>
                          )}
                          {!!removed?.length && (
                            <span className="block system-xs-regular text-text-warning">
                              {t(($) => $['batchModelReplacement.removed'], {
                                parameters: removed.join(', '),
                              })}
                            </span>
                          )}
                        </span>
                      </label>
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </Fieldset>
        {applyError && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {applyError === 'changed'
              ? t(($) => $['batchModelReplacement.changed'])
              : t(($) => $['batchModelReplacement.unavailable'])}
          </p>
        )}
        <p role="status" className="system-sm-regular text-text-secondary">
          {target &&
            (rules.isPending
              ? t(($) => $['batchModelReplacement.checking'])
              : !failedQuery &&
                t(($) => $['batchModelReplacement.summary'], {
                  replacements,
                  selected: selectedCount,
                }))}
        </p>
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button type="button" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button
          type="submit"
          variant="primary"
          disabled={nodesReadOnly || !!failedQuery || replacements === 0}
        >
          {t(($) => $['batchModelReplacement.apply'])}
        </Button>
      </DialogFooter>
    </form>
  )
}

export function BatchModelReplacement() {
  const { t } = useTranslation(['workflow'])
  const [open, setOpen] = useState(false)
  const { nodesReadOnly } = useNodesReadOnly()

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button size="small" type="button" disabled={nodesReadOnly} />}>
        {t(($) => $['batchModelReplacement.title'])}
      </DialogTrigger>
      <DialogContent className="w-128">
        {open && <BatchModelReplacementForm onApplied={() => setOpen(false)} />}
      </DialogContent>
    </Dialog>
  )
}
