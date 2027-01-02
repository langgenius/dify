import type {
  Emoji,
  WorkflowToolOutputSource,
  WorkflowToolProviderOutputParameter,
  WorkflowToolProviderOutputSchema,
  WorkflowToolProviderParameter,
  WorkflowToolProviderRequest,
} from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import {
  SheetBody,
  SheetClose,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { produce } from 'immer'
import { memo, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '@/app/components/base/icon-picker'
import LabelSelector from '@/app/components/tools/labels/selector'
import { normalizeWorkflowOutputName } from '@/app/components/workflow/utils/variable'
import { toast } from '@/app/notifications'
import ConfirmModal from './confirm-modal'
import { DeleteWorkflowToolDialog } from './delete-workflow-tool-dialog'
import {
  buildWorkflowToolRequestPayload,
  getReservedWorkflowOutputParameters,
  getWorkflowOutputParameters,
  hasReservedWorkflowOutputConflict,
  isWorkflowToolNameValid,
} from './helpers'
import MethodSelector from './method-selector'
import {
  getDuplicateWorkflowOutputGroups,
  getSourceNodeDisplayName,
  getUniqueWorkflowOutputSources,
} from './utils'

type WorkflowToolPayload = {
  icon: Emoji
  label: string
  name: string
  description: string
  parameters: WorkflowToolProviderParameter[]
  outputParameters?: WorkflowToolProviderOutputParameter[]
  labels: string[]
  privacy_policy: string
  tool?: {
    output_schema?: WorkflowToolProviderOutputSchema
  }
  workflow_tool_id?: string
  workflow_app_id?: string
}

type WorkflowToolSheetContentProps = {
  isAdd?: boolean
  payload: WorkflowToolPayload
  /** Names verified safe by the workflow graph. Absent outside the workflow editor. */
  nonConflictingOutputNames?: string[]
  /** Names reused on exclusive branches with clashing types, mapped to those types. Editor only. */
  outputTypeConflicts?: ReadonlyMap<string, string[]>
  isSaving?: boolean
  onDeleted?: () => void
  onCreate?: (payload: WorkflowToolProviderRequest & { workflow_app_id: string }) => void
  onSave?: (
    payload: WorkflowToolProviderRequest &
      Partial<{
        workflow_app_id: string
        workflow_tool_id: string
      }>,
  ) => void
}

const WorkflowToolOutputName = memo(
  ({
    conflictingTypes,
    duplicateSources,
    item,
    reservedOutputParameters,
  }: {
    /** Set when the repeated name only clashes on type (exclusive branches). */
    conflictingTypes?: string[]
    duplicateSources?: WorkflowToolOutputSource[]
    item: WorkflowToolProviderOutputParameter
    reservedOutputParameters: WorkflowToolProviderOutputParameter[]
  }) => {
    const outputNameId = useId()

    const { t } = useTranslation(['tools', 'workflow'])
    const reservedOutputDuplicateTip = t(
      ($) => $['createTool.toolOutput.reservedParameterDuplicateTip'],
      { ns: 'tools' },
    )
    const sourceNodeLabel = t(($) => $['createTool.toolOutput.sourceNode'], { ns: 'tools' })
    const duplicateOutputTip = conflictingTypes
      ? t(($) => $['errorMsg.conflictingOutputVariableTypes'], {
          ns: 'workflow',
          variable: normalizeWorkflowOutputName(item.name),
          types: conflictingTypes.join(', '),
        })
      : t(($) => $['errorMsg.duplicateOutputVariable'], {
          ns: 'workflow',
          variable: normalizeWorkflowOutputName(item.name),
        })
    const hasReservedNameConflict =
      !item.reserved && hasReservedWorkflowOutputConflict(reservedOutputParameters, item.name)
    const hasDuplicateNameConflict = !item.reserved && !!duplicateSources
    const sources = duplicateSources || []

    return (
      <div className="text-[13px] leading-4.5">
        <div className="flex min-w-0 items-center gap-x-1">
          <span id={outputNameId} className="truncate font-medium text-text-primary">
            {item.name}
          </span>
          {item.reserved && (
            <span className="shrink-0 text-xs leading-4.5 text-[#ec4a0a]">
              {t(($) => $['createTool.toolOutput.reserved'], { ns: 'tools' })}
            </span>
          )}
          {hasReservedNameConflict || hasDuplicateNameConflict ? (
            <Infotip>
              <InfotipTrigger
                aria-labelledby={outputNameId}
                className="m-0.5 text-text-warning-secondary"
                size="sm"
                iconVariant="warning"
              />
              <InfotipContent
                aria-labelledby={outputNameId}
                className={hasDuplicateNameConflict ? 'w-60' : 'w-45'}
              >
                <div className="space-y-2">
                  {hasReservedNameConflict ? <p>{reservedOutputDuplicateTip}</p> : null}
                  {hasDuplicateNameConflict ? (
                    <div className="space-y-1.5">
                      <p>{duplicateOutputTip}</p>
                      {sources.length > 0 ? (
                        <ul className="space-y-1">
                          {sources.map((source) => {
                            const sourceTitle = getSourceNodeDisplayName(source, sources)
                            return (
                              <li key={source.nodeId}>
                                {sourceNodeLabel}: <span translate="no">{sourceTitle}</span>
                              </li>
                            )
                          })}
                        </ul>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              </InfotipContent>
            </Infotip>
          ) : null}
        </div>
        <div className="text-text-tertiary">{item.type}</div>
        {hasDuplicateNameConflict && item.source ? (
          <div className="system-xs-regular wrap-break-word text-text-tertiary">
            {sourceNodeLabel} ·{' '}
            <span translate="no">{getSourceNodeDisplayName(item.source, sources)}</span>
          </div>
        ) : null}
      </div>
    )
  },
)

export function WorkflowToolSheetContent(props: WorkflowToolSheetContentProps) {
  const { t } = useTranslation(['common', 'navigation'])

  return (
    <SheetContent className="w-160">
      <SheetHeader>
        <SheetTitle>{t(($) => $['common.workflowAsTool'], { ns: 'navigation' })}</SheetTitle>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <WorkflowToolForm {...props} />
    </SheetContent>
  )
}

/** The body and footer of a sheet that creates or edits a workflow tool. */
export function WorkflowToolForm({
  isAdd,
  payload,
  nonConflictingOutputNames,
  outputTypeConflicts,
  isSaving,
  onDeleted,
  onSave,
  onCreate,
}: WorkflowToolSheetContentProps) {
  const { t } = useTranslation(['workflow', 'common', 'tools', 'navigation'])
  const parameterId = useId()
  const toolNameLabelId = useId()

  const [emoji, setEmoji] = useState<Emoji>(payload.icon)
  const [label, setLabel] = useState<string>(payload.label)
  const [name, setName] = useState(payload.name)
  const [description, setDescription] = useState(payload.description)
  const [parameters, setParameters] = useState<WorkflowToolProviderParameter[]>(payload.parameters)
  const rawOutputParameters = payload.outputParameters
  const outputSchema = payload.tool?.output_schema
  const outputParameters: WorkflowToolProviderOutputParameter[] = getWorkflowOutputParameters(
    rawOutputParameters,
    outputSchema,
  )
  const reservedOutputParameters = useMemo(() => getReservedWorkflowOutputParameters(t), [t])
  const duplicateOutputSourceGroups = useMemo(() => {
    const groups = getDuplicateWorkflowOutputGroups(outputParameters)
    const sourceGroups = new Map<string, WorkflowToolOutputSource[]>()

    const safeNames = new Set(nonConflictingOutputNames)
    for (const [name, outputs] of groups) {
      // Only the editor has the graph needed to prove mutual exclusivity. Keep the warning in
      // standalone tool configuration (or whenever any Output node still has a conflict).
      if (!safeNames.has(name)) sourceGroups.set(name, getUniqueWorkflowOutputSources(outputs))
    }

    return sourceGroups
  }, [outputParameters, nonConflictingOutputNames])

  const handleParameterChange = (key: string, value: string, index: number) => {
    const newData = produce(parameters, (draft: WorkflowToolProviderParameter[]) => {
      if (key === 'description') draft[index]!.description = value
      else draft[index]!.form = value
    })
    setParameters(newData)
  }
  const [labels, setLabels] = useState<string[]>(payload.labels)
  const handleLabelSelect = (value: string[]) => {
    setLabels(value)
  }
  const [privacyPolicy, setPrivacyPolicy] = useState(payload.privacy_policy)
  const [confirmModalOpen, setConfirmModalOpen] = useState(false)

  const onConfirm = () => {
    if (isSaving) return

    let errorMessage = ''
    if (!label)
      errorMessage = t(($) => $['errorMsg.fieldRequired'], {
        ns: 'common',
        field: t(($) => $['createTool.name'], { ns: 'tools' }),
      })

    if (!name)
      errorMessage = t(($) => $['errorMsg.fieldRequired'], {
        ns: 'common',
        field: t(($) => $['createTool.nameForToolCall'], { ns: 'tools' }),
      })

    if (!isWorkflowToolNameValid(name))
      errorMessage =
        t(($) => $['createTool.nameForToolCall'], { ns: 'tools' }) +
        t(($) => $['createTool.nameForToolCallTip'], { ns: 'tools' })

    if (errorMessage) {
      toast.error(errorMessage)
      return
    }

    const requestParams = buildWorkflowToolRequestPayload({
      name,
      description,
      emoji,
      label,
      parameters,
      labels,
      privacyPolicy,
    })
    if (!isAdd) {
      onSave?.({
        ...requestParams,
        workflow_tool_id: payload.workflow_tool_id!,
      })
    } else {
      onCreate?.({
        ...requestParams,
        workflow_app_id: payload.workflow_app_id!,
      })
    }
  }

  return (
    <>
      <form
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(event) => {
          event.preventDefault()
          if (isAdd) onConfirm()
          else setConfirmModalOpen(true)
        }}
      >
        <SheetBody className="space-y-4">
          {/* name & icon */}
          <IconPicker
            value={{
              type: 'emoji',
              icon: emoji.content,
              background: emoji.background,
            }}
            onValueChange={(payload) => {
              if (payload.type === 'emoji')
                setEmoji({ content: payload.icon, background: payload.background })
            }}
          >
            <Field name="label" className="gap-0">
              <FieldLabel className="py-2 text-text-primary">
                {t(($) => $['createTool.name'], { ns: 'tools' })}{' '}
                <span aria-hidden className="ms-1 text-text-destructive">
                  *
                </span>
              </FieldLabel>
              <div className="flex items-center justify-between gap-3">
                <IconPickerTrigger
                  size="xl"
                  aria-label={t(($) => $['createTool.changeIcon'], { ns: 'tools' })}
                />
                <Input
                  size="lg"
                  className="min-w-0 flex-1"
                  placeholder={t(($) => $['createTool.toolNamePlaceHolder'], { ns: 'tools' })}
                  value={label}
                  onValueChange={(value) => setLabel(value)}
                />
              </div>
            </Field>
            <IconPickerContent enableImageUpload={false} />
          </IconPicker>
          {/* name for tool call */}
          <Field name="name" className="gap-0" invalid={!isWorkflowToolNameValid(name)}>
            <div className="flex items-center py-2 system-sm-medium text-text-primary">
              <FieldLabel id={toolNameLabelId} className="py-0 text-text-primary">
                {t(($) => $['createTool.nameForToolCall'], { ns: 'tools' })}
              </FieldLabel>
              <span aria-hidden className="ms-1 text-text-destructive">
                *
              </span>
              <Infotip>
                <InfotipTrigger aria-labelledby={toolNameLabelId} className="ms-1" />
                <InfotipContent aria-labelledby={toolNameLabelId} className="w-45">
                  {t(($) => $['createTool.nameForToolCallPlaceHolder'], { ns: 'tools' })}
                </InfotipContent>
              </Infotip>
            </div>
            <Input
              size="lg"
              placeholder={t(($) => $['createTool.nameForToolCallPlaceHolder'], { ns: 'tools' })}
              value={name}
              onValueChange={(value) => setName(value)}
            />
            {!isWorkflowToolNameValid(name) && (
              <FieldError match className="py-0 text-xs leading-4.5">
                {t(($) => $['createTool.nameForToolCallTip'], { ns: 'tools' })}
              </FieldError>
            )}
          </Field>
          {/* description */}
          <Field name="description" className="gap-0">
            <FieldLabel className="py-2 text-text-primary">
              {t(($) => $['createTool.description'], { ns: 'tools' })}
            </FieldLabel>
            <Textarea
              placeholder={t(($) => $['createTool.descriptionPlaceholder'], { ns: 'tools' })}
              value={description}
              onValueChange={(value) => setDescription(value)}
            />
          </Field>
          {/* Tool Input  */}
          <div>
            <div className="py-2 system-sm-medium text-text-primary">
              {t(($) => $['createTool.toolInput.title'], { ns: 'tools' })}
            </div>
            <div className="w-full overflow-x-auto rounded-lg border border-divider-regular">
              <table className="w-full text-xs leading-4.5 font-normal text-text-secondary">
                <thead className="text-text-tertiary uppercase">
                  <tr className="border-b border-divider-regular">
                    <th className="w-39 p-2 ps-3 font-medium">
                      {t(($) => $['createTool.toolInput.name'], { ns: 'tools' })}
                    </th>
                    <th className="w-25.5 p-2 ps-3 font-medium">
                      {t(($) => $['createTool.toolInput.method'], { ns: 'tools' })}
                    </th>
                    <th id={`${parameterId}-description`} className="p-2 ps-3 font-medium">
                      {t(($) => $['createTool.toolInput.description'], { ns: 'tools' })}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {parameters.map((item, index) => (
                    <tr key={index} className="border-b border-divider-regular last:border-0">
                      <td className="max-w-39 p-2 ps-3">
                        <div className="text-[13px] leading-4.5">
                          <div className="flex">
                            <span
                              id={`${parameterId}-${index}-name`}
                              className="truncate font-medium text-text-primary"
                            >
                              {item.name}
                            </span>
                            <span className="shrink-0 ps-1 text-xs leading-4.5 text-[#ec4a0a]">
                              {item.required
                                ? t(($) => $['createTool.toolInput.required'], { ns: 'tools' })
                                : ''}
                            </span>
                          </div>
                          <div className="text-text-tertiary">{item.type}</div>
                        </div>
                      </td>
                      <td>
                        {item.name === '__image' && (
                          <div
                            className={cn(
                              'flex h-9 min-h-14 cursor-default items-center gap-1 bg-transparent px-3 py-2',
                            )}
                          >
                            <div
                              className={cn(
                                'grow truncate text-[13px] leading-4.5 text-text-secondary',
                              )}
                            >
                              {t(($) => $['createTool.toolInput.methodParameter'], {
                                ns: 'tools',
                              })}
                            </div>
                          </div>
                        )}
                        {item.name !== '__image' && (
                          <MethodSelector
                            value={item.form}
                            onChange={(value) => handleParameterChange('form', value, index)}
                          />
                        )}
                      </td>
                      <td className="w-59 p-2 ps-3 text-text-tertiary">
                        <input
                          type="text"
                          aria-labelledby={`${parameterId}-${index}-name ${parameterId}-description`}
                          className="w-full appearance-none rounded-sm bg-transparent text-[13px] leading-4.5 font-normal text-text-secondary caret-primary-600 outline-hidden placeholder:text-text-quaternary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                          placeholder={t(($) => $['createTool.toolInput.descriptionPlaceholder'], {
                            ns: 'tools',
                          })}
                          value={item.description}
                          onChange={(e) =>
                            handleParameterChange('description', e.target.value, index)
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          {/* Tool Output  */}
          <div>
            <div className="py-2 system-sm-medium text-text-primary">
              {t(($) => $['createTool.toolOutput.title'], { ns: 'tools' })}
            </div>
            <div className="w-full overflow-x-auto rounded-lg border border-divider-regular">
              <table className="w-full text-xs leading-4.5 font-normal text-text-secondary">
                <thead className="text-text-tertiary uppercase">
                  <tr className="border-b border-divider-regular">
                    <th className="w-39 p-2 ps-3 font-medium">
                      {t(($) => $['createTool.name'], { ns: 'tools' })}
                    </th>
                    <th className="p-2 ps-3 font-medium">
                      {t(($) => $['createTool.toolOutput.description'], { ns: 'tools' })}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {[...reservedOutputParameters, ...outputParameters].map((item, index) => (
                    <tr
                      key={
                        item.reserved
                          ? `reserved-${item.name}`
                          : item.source
                            ? `${item.source.nodeId}-${item.source.outputIndex}`
                            : `output-${item.name}-${index}`
                      }
                      className="border-b border-divider-regular last:border-0"
                    >
                      <td className="max-w-39 p-2 ps-3">
                        <WorkflowToolOutputName
                          conflictingTypes={outputTypeConflicts?.get(
                            normalizeWorkflowOutputName(item.name),
                          )}
                          duplicateSources={duplicateOutputSourceGroups.get(
                            normalizeWorkflowOutputName(item.name),
                          )}
                          item={item}
                          reservedOutputParameters={reservedOutputParameters}
                        />
                      </td>
                      <td className="w-59 p-2 ps-3 text-text-tertiary">
                        <span className="text-[13px] leading-4.5 font-normal text-text-secondary">
                          {item.description}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          {/* Tags */}
          <div>
            <LabelSelector
              label={t(($) => $['createTool.toolInput.label'], { ns: 'tools' })}
              value={labels}
              onChange={handleLabelSelect}
            />
          </div>
          {/* Privacy Policy */}
          <Field name="privacy_policy" className="gap-0">
            <FieldLabel className="py-2 text-text-primary">
              {t(($) => $['createTool.privacyPolicy'], { ns: 'tools' })}
            </FieldLabel>
            <Input
              size="lg"
              value={privacyPolicy}
              onValueChange={(value) => setPrivacyPolicy(value)}
              placeholder={t(($) => $['createTool.privacyPolicyPlaceholder'], { ns: 'tools' })}
            />
          </Field>
        </SheetBody>
        <SheetFooter>
          {!isAdd && onDeleted && payload.workflow_tool_id && (
            <DeleteWorkflowToolDialog
              workflowToolId={payload.workflow_tool_id}
              onDeleted={onDeleted}
            />
          )}
          <SheetClose render={<Button />}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </SheetClose>
          <Button variant="primary" type="submit" loading={isSaving}>
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        </SheetFooter>
      </form>
      <ConfirmModal
        show={confirmModalOpen}
        isConfirming={isSaving}
        onClose={() => setConfirmModalOpen(false)}
        onConfirm={onConfirm}
      />
    </>
  )
}
