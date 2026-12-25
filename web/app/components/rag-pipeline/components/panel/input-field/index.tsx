import type { PopoverChangeEventDetails, PopoverPositionerProps } from '@langgenius/dify-ui/popover'
import type { InputFieldEditorProps } from './editor'
import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { Node } from '@/app/components/workflow/types'
import type { InputVar, RAGPipelineVariables } from '@/models/pipeline'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import {
  Popover,
  PopoverClose,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { Separator } from '@langgenius/dify-ui/separator'
import { lazy, memo, Suspense, useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNodes, useStore as useReactFlowStore } from 'reactflow'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { useInputFieldPanel } from '../../../hooks/use-input-field-panel'
import FieldList from './field-list'
import FooterTip from './footer-tip'
import Datasource from './label-right-content/datasource'
import GlobalInputs from './label-right-content/global-inputs'

const InputFieldEditorPanel = lazy(() => import('./editor'))
const PreviewPanel = lazy(() => import('./preview'))

const OVERLAY_COLLISION_AVOIDANCE = {
  side: 'flip',
  align: 'shift',
  fallbackAxisSide: 'none',
} as const satisfies PopoverPositionerProps['collisionAvoidance']

const InputFieldPanel = () => {
  const panelTitleId = useId()
  const uniqueInputsLabelId = useId()
  const panelRef = useRef<HTMLElement>(null)

  const { t } = useTranslation(['common', 'datasetPipeline'])
  const direction = useDirection()
  const canvas = useReactFlowStore((s) => s.domNode)
  const nodes = useNodes<DataSourceNodeType>()
  const { closeAllInputFieldPanels, isPreviewing, isEditing } = useInputFieldPanel()
  const setShowInputFieldPreviewPanel = useStore((s) => s.setShowInputFieldPreviewPanel)
  const inputFieldEditPanelProps = useStore((s) => s.inputFieldEditPanelProps)
  const [shownEditorProps, setShownEditorProps] = useState<InputFieldEditorProps | null>(null)
  if (inputFieldEditPanelProps && inputFieldEditPanelProps !== shownEditorProps)
    setShownEditorProps(inputFieldEditPanelProps)

  const canEdit = useHooksStore((s) => s.accessControl.canEdit)
  const shouldIgnoreInputFieldChange = !canEdit || isPreviewing
  const isReadonly = shouldIgnoreInputFieldChange || isEditing
  const ragPipelineVariables = useStore((state) => state.ragPipelineVariables)
  const setRagPipelineVariables = useStore((state) => state.setRagPipelineVariables)

  const getInputFieldsMap = () => {
    const inputFieldsMap: Record<string, InputVar[]> = {}
    ragPipelineVariables?.forEach((variable) => {
      const { belong_to_node_id: nodeId, ...varConfig } = variable
      if (inputFieldsMap[nodeId]) inputFieldsMap[nodeId].push(varConfig)
      else inputFieldsMap[nodeId] = [varConfig]
    })
    return inputFieldsMap
  }
  const [inputFieldsMap, setInputFieldsMap] = useState(getInputFieldsMap)
  // Consecutive updates build on the latest map before the next render.
  const inputFieldsMapRef = useRef(inputFieldsMap)

  const { handleSyncWorkflowDraft } = useNodesSyncDraft()

  const datasourceNodeDataMap = useMemo(() => {
    const datasourceNodeDataMap: Record<string, DataSourceNodeType> = {}
    const datasourceNodes: Node<DataSourceNodeType>[] = nodes.filter(
      (node) => node.data.type === BlockEnum.DataSource,
    )
    datasourceNodes.forEach((node) => {
      const { id, data } = node
      datasourceNodeDataMap[id] = data
    })
    return datasourceNodeDataMap
  }, [nodes])

  const updateInputFields = useCallback(
    async (key: string, value: InputVar[]) => {
      if (shouldIgnoreInputFieldChange) return

      const nextInputFieldsMap = { ...inputFieldsMapRef.current, [key]: value }
      inputFieldsMapRef.current = nextInputFieldsMap
      setInputFieldsMap(nextInputFieldsMap)
      const datasourceNodeInputFields: RAGPipelineVariables = []
      const globalInputFields: RAGPipelineVariables = []
      Object.keys(nextInputFieldsMap).forEach((key) => {
        const inputFields = nextInputFieldsMap[key]
        inputFields!.forEach((inputField) => {
          if (key === 'shared') {
            globalInputFields.push({
              ...inputField,
              belong_to_node_id: key,
            })
          } else {
            datasourceNodeInputFields.push({
              ...inputField,
              belong_to_node_id: key,
            })
          }
        })
      })
      // Datasource node input fields come first, then global input fields
      const newRagPipelineVariables = [...datasourceNodeInputFields, ...globalInputFields]
      setRagPipelineVariables?.(newRagPipelineVariables)
      handleSyncWorkflowDraft()
    },
    [shouldIgnoreInputFieldChange, setRagPipelineVariables, handleSyncWorkflowDraft],
  )

  const handlePreviewOpenChange = useCallback(
    (nextOpen: boolean, eventDetails: PopoverChangeEventDetails) => {
      if (
        !nextOpen &&
        (eventDetails.reason === 'outside-press' || eventDetails.reason === 'focus-out')
      ) {
        eventDetails.cancel()
        return
      }
      setShowInputFieldPreviewPanel?.(nextOpen)
    },
    [setShowInputFieldPreviewPanel],
  )

  const handleEditorOpenChange = useCallback(
    (nextOpen: boolean, eventDetails: PopoverChangeEventDetails) => {
      if (
        !nextOpen &&
        (eventDetails.reason === 'outside-press' || eventDetails.reason === 'focus-out')
      ) {
        eventDetails.cancel()
        return
      }
      if (!nextOpen) inputFieldEditPanelProps?.onClose()
    },
    [inputFieldEditPanelProps],
  )

  const handleEditorOpenChangeComplete = useCallback(
    (nextOpen: boolean) => {
      if (nextOpen || isEditing) return
      setShownEditorProps(null)
    },
    [isEditing],
  )

  const startCollisionPadding = 56
  const endCollisionPadding = 4
  const horizontalCollisionPadding = {
    left: direction === 'rtl' ? endCollisionPadding : startCollisionPadding,
    right: direction === 'rtl' ? startCollisionPadding : endCollisionPadding,
  }
  const sharedPositionerProps = {
    anchor: panelRef,
    side: 'inline-start',
    align: 'start',
    sideOffset: 4,
    collisionBoundary: canvas ?? 'clipping-ancestors',
    collisionAvoidance: OVERLAY_COLLISION_AVOIDANCE,
  } as const satisfies PopoverPositionerProps

  const allVariableNames = useMemo(() => {
    return ragPipelineVariables?.map((variable) => variable.variable) || []
  }, [ragPipelineVariables])

  return (
    <section
      ref={panelRef}
      aria-labelledby={panelTitleId}
      className="me-1 flex h-full w-100 flex-col rounded-2xl border-y-[0.5px] border-s-[0.5px] border-components-panel-border bg-components-panel-bg-alt shadow-xl shadow-shadow-shadow-5"
    >
      <div className="flex shrink-0 items-center p-4 pb-0">
        <div id={panelTitleId} className="grow system-xl-semibold text-text-primary">
          {t(($) => $['inputFieldPanel.title'], { ns: 'datasetPipeline' })}
        </div>
        <Popover open={isPreviewing} modal={false} onOpenChange={handlePreviewOpenChange}>
          <PopoverTrigger
            render={
              <Button
                variant="ghost"
                size="sm"
                className={cn(
                  'shrink-0',
                  isPreviewing && 'bg-state-accent-active text-text-accent',
                )}
                disabled={isEditing}
              />
            }
          >
            <span aria-hidden className="i-ri-eye-line size-3.5" />
            <span>{t(($) => $['operations.preview'], { ns: 'datasetPipeline' })}</span>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverPositioner
              {...sharedPositionerProps}
              collisionPadding={{ ...horizontalCollisionPadding, top: 56, bottom: 4 }}
            >
              <PopoverPopup className="flex h-(--anchor-height) max-h-(--available-height) w-120 max-w-(--available-width) flex-col overflow-y-auto overscroll-contain rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl shadow-shadow-shadow-5">
                <div className="flex items-center gap-x-2 px-4 pt-1">
                  <div className="grow py-1">
                    <PopoverTitle className="inline-flex">
                      <Badge tone="accent">
                        {t(($) => $['operations.preview'], { ns: 'datasetPipeline' })}
                      </Badge>
                    </PopoverTitle>
                  </div>
                  <PopoverClose
                    render={
                      <IconButton
                        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                        size="md"
                      >
                        <span aria-hidden className="i-ri-close-line size-4 text-text-tertiary" />
                      </IconButton>
                    }
                  />
                </div>
                <Suspense fallback={null}>
                  <PreviewPanel />
                </Suspense>
              </PopoverPopup>
            </PopoverPositioner>
          </PopoverPortal>
        </Popover>
        <Separator decorative orientation="vertical" className="mx-1 h-3" />
        <IconButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          size="md"
          onClick={closeAllInputFieldPanels}
        >
          <span aria-hidden className="i-ri-close-line size-4 text-text-tertiary" />
        </IconButton>
      </div>
      <Popover
        open={isEditing}
        modal={false}
        onOpenChange={handleEditorOpenChange}
        onOpenChangeComplete={handleEditorOpenChangeComplete}
      >
        <PopoverPortal>
          <PopoverPositioner
            {...sharedPositionerProps}
            collisionPadding={{ ...horizontalCollisionPadding, top: 56, bottom: 48 }}
          >
            <PopoverPopup className="flex h-fit max-h-(--available-height) w-100 max-w-(--available-width) flex-col overflow-y-auto overscroll-contain rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-2xl shadow-shadow-shadow-9">
              {shownEditorProps ? (
                <>
                  <div className="flex items-center justify-between gap-2 ps-4 pe-2.5 pt-2.5 pb-1">
                    <PopoverTitle className="system-xl-semibold text-text-primary">
                      {shownEditorProps.initialData
                        ? t(($) => $['inputFieldPanel.editInputField'], { ns: 'datasetPipeline' })
                        : t(($) => $['inputFieldPanel.addInputField'], { ns: 'datasetPipeline' })}
                    </PopoverTitle>
                    <PopoverClose
                      render={
                        <IconButton
                          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                          size="lg"
                        >
                          <span aria-hidden className="i-ri-close-line size-4 text-text-tertiary" />
                        </IconButton>
                      }
                    />
                  </div>
                  <Suspense fallback={null}>
                    <InputFieldEditorPanel {...shownEditorProps} />
                  </Suspense>
                </>
              ) : null}
            </PopoverPopup>
          </PopoverPositioner>
        </PopoverPortal>
      </Popover>
      <div className="shrink-0 px-4 pt-1 pb-2 system-sm-regular text-text-tertiary">
        {t(($) => $['inputFieldPanel.description'], { ns: 'datasetPipeline' })}
      </div>
      <div className="flex grow flex-col overflow-y-auto">
        {/* Unique Inputs for Each Entrance */}
        <div className="flex h-6 items-center gap-x-0.5 px-4 pt-2">
          <span
            id={uniqueInputsLabelId}
            className="system-sm-semibold-uppercase text-text-secondary"
          >
            {t(($) => $['inputFieldPanel.uniqueInputs.title'], { ns: 'datasetPipeline' })}
          </span>
          <Infotip>
            <InfotipTrigger aria-labelledby={uniqueInputsLabelId} />
            <InfotipContent aria-labelledby={uniqueInputsLabelId} className="max-w-60">
              {t(($) => $['inputFieldPanel.uniqueInputs.tooltip'], { ns: 'datasetPipeline' })}
            </InfotipContent>
          </Infotip>
        </div>
        <div className="flex flex-col gap-y-1 py-1">
          {Object.keys(datasourceNodeDataMap).map((key) => {
            const inputFields = inputFieldsMap[key] || []
            return (
              <FieldList
                key={key}
                nodeId={key}
                LabelRightContent={<Datasource nodeData={datasourceNodeDataMap[key]!} />}
                inputFields={inputFields}
                readonly={isReadonly}
                labelClassName="pt-1 pb-1"
                handleInputFieldsChange={updateInputFields}
                allVariableNames={allVariableNames}
              />
            )
          })}
        </div>
        {/* Global Inputs */}
        <FieldList
          nodeId="shared"
          LabelRightContent={<GlobalInputs />}
          inputFields={inputFieldsMap.shared || []}
          readonly={isReadonly}
          labelClassName="pt-2 pb-1"
          handleInputFieldsChange={updateInputFields}
          allVariableNames={allVariableNames}
        />
      </div>
      <FooterTip />
    </section>
  )
}

export default memo(InputFieldPanel)
