'use client'

import type { ReactElement } from 'react'
import type { FormInputSchema } from '../form-input-item.helpers'
import type { CredentialFormSchemaSelect } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Tool } from '@/app/components/tools/types'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import type { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import type { Node, ToolWithProvider, ValueSelector, Var } from '@/app/components/workflow/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import {
  PreviewCard,
  PreviewCardPopup,
  PreviewCardPortal,
  PreviewCardPositioner,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { VarBlockIcon } from '@/app/components/workflow/block-icon'
import TypeSelector from '@/app/components/workflow/nodes/_base/components/selector'
import VariableIconWithColor from '@/app/components/workflow/nodes/_base/components/variable/variable-label/variable-icon-with-color'
import RemoveButton from '../remove-button'
import ConstantField from './constant-field'

export type HoverPopup =
  | { kind: 'full-path'; panel: ReactElement }
  | { kind: 'invalid-variable'; message: string }

type Props = {
  className?: string
  controlFocus: number
  currentProvider?: ToolWithProvider | TriggerWithProvider
  currentTool?: Tool
  handleClearVar: () => void
  handleVarKindTypeChange: (value: VarKindType) => void
  handleVariableJump: (nodeId: string) => void
  hasValue: boolean
  inputRef: React.RefObject<HTMLInputElement | null>
  inTable?: boolean
  isAddBtnTrigger?: boolean
  isConstant: boolean
  isException: boolean
  isFocus: boolean
  isInTable?: boolean
  isJustShowValue?: boolean
  isLoading: boolean
  isShowAPart: boolean
  isShowNodeName: boolean
  isSupportConstantValue?: boolean
  maxNodeNameWidth: number
  maxTypeWidth: number
  maxVarNameWidth: number
  onChange: (value: ValueSelector | string, varKindType: VarKindType, varInfo?: Var) => void
  onRemove?: () => void
  open: boolean
  outputVarNode?: Node['data'] | null
  outputVarNodeId?: string
  placeholder?: string
  readonly: boolean
  schemaWithDynamicSelect?: Partial<Omit<FormInputSchema, 'default'>>
  /** Lazy-load tool dynamic-select options when the constant-mode select opens. */
  onConstantFieldOpenChange?: (open: boolean) => void
  setControlFocus: (value: number) => void
  setOpen: (value: boolean) => void
  showErrorIcon?: boolean
  hoverPopup: HoverPopup | null
  triggerRef: React.RefObject<HTMLDivElement | null>
  type?: string
  typePlaceHolder?: string
  value: ValueSelector | string
  valueTypePlaceHolder?: string
  varKindType: VarKindType
  varKindTypes: Array<{ label: string; value: VarKindType }>
  varName: string
  variableCategory: string
}

const VarReferencePickerTrigger = ({
  className,
  controlFocus,
  handleClearVar,
  handleVarKindTypeChange,
  handleVariableJump,
  hasValue,
  inputRef,
  isAddBtnTrigger,
  isConstant,
  isException,
  isFocus,
  isInTable,
  isJustShowValue,
  isLoading,
  isShowAPart,
  isShowNodeName,
  isSupportConstantValue,
  maxNodeNameWidth,
  maxTypeWidth,
  maxVarNameWidth,
  onChange,
  onRemove,
  open,
  outputVarNode,
  outputVarNodeId,
  placeholder,
  readonly,
  schemaWithDynamicSelect,
  onConstantFieldOpenChange,
  setControlFocus,
  setOpen,
  showErrorIcon = false,
  hoverPopup,
  triggerRef,
  type,
  typePlaceHolder,
  value,
  valueTypePlaceHolder,
  varKindType,
  varKindTypes,
  varName,
  variableCategory,
}: Props) => {
  const { t } = useTranslation(['common'])
  const handleTriggerReadonlyClick = (e: React.MouseEvent<HTMLElement>) => {
    if (!readonly) return
    e.preventDefault()
    e.stopPropagation()
  }

  const pill = (
    <div
      className={cn(
        'h-full items-center rounded-[5px] px-1.5',
        hasValue ? 'inline-flex bg-components-badge-white-to-dark' : 'flex',
      )}
    >
      {hasValue ? (
        <>
          {isShowNodeName && (
            // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Optional Cmd/Ctrl+click node jump shortcut inside the picker trigger; PopoverTrigger owns keyboard activation.
            <div
              className="flex items-center"
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey) handleVariableJump(outputVarNodeId || '')
              }}
            >
              <div className="h-3 px-px">
                {'type' in (outputVarNode || {}) && outputVarNode?.type && (
                  <VarBlockIcon type={outputVarNode.type} className="text-text-primary" />
                )}
              </div>
              <div
                className="mx-0.5 truncate text-xs font-medium text-text-secondary"
                title={outputVarNode?.title}
                style={{ maxWidth: maxNodeNameWidth }}
              >
                {outputVarNode?.title}
              </div>
              <span aria-hidden className="me-0.5 i-custom-public-common-line-3 h-3 w-1.25" />
            </div>
          )}
          {isShowAPart && (
            <div className="flex items-center">
              <span aria-hidden="true" className="i-ri-more-line size-3 text-text-secondary" />
              <span
                aria-hidden
                className="me-0.5 i-custom-public-common-line-3 h-3 w-1.25 text-divider-deep"
              />
            </div>
          )}
          <div className="flex items-center text-text-accent">
            {isLoading && (
              <span
                aria-hidden="true"
                className="i-ri-loader-4-line size-3.5 animate-spin text-text-secondary motion-reduce:animate-none"
              />
            )}
            <VariableIconWithColor
              variables={value as ValueSelector}
              variableCategory={variableCategory}
              isExceptionVariable={isException}
            />
            <div
              className={cn(
                'ms-0.5 truncate text-xs font-medium',
                isException && 'text-text-warning',
              )}
              title={varName}
              style={{ maxWidth: maxVarNameWidth }}
            >
              {varName}
            </div>
          </div>
          <div
            className="ms-0.5 truncate text-center system-xs-regular text-text-tertiary capitalize"
            title={type}
            style={{ maxWidth: maxTypeWidth }}
          >
            {type}
          </div>
          {showErrorIcon && (
            <span
              aria-hidden="true"
              className="ms-0.5 i-ri-error-warning-fill size-3 text-text-destructive"
            />
          )}
        </>
      ) : (
        <div
          className={`overflow-hidden ${readonly ? 'text-components-input-text-disabled' : 'text-components-input-text-placeholder'} system-sm-regular text-ellipsis`}
        >
          {isLoading ? (
            <div className="flex items-center">
              <span
                aria-hidden="true"
                className="me-1 i-ri-loader-4-line size-3.5 animate-spin text-text-secondary motion-reduce:animate-none"
              />
              <span>{placeholder}</span>
            </div>
          ) : (
            placeholder
          )}
        </div>
      )}
    </div>
  )

  const hoveredPill =
    hoverPopup?.kind === 'full-path' ? (
      <PreviewCard>
        <PreviewCardTrigger delay={300} closeDelay={200} render={pill} />
        <PreviewCardPortal>
          <PreviewCardPositioner>
            <PreviewCardPopup>{hoverPopup.panel}</PreviewCardPopup>
          </PreviewCardPositioner>
        </PreviewCardPortal>
      </PreviewCard>
    ) : hoverPopup?.kind === 'invalid-variable' ? (
      <Tooltip>
        <TooltipTrigger render={pill} />
        <TooltipContent>{hoverPopup.message}</TooltipContent>
      </Tooltip>
    ) : (
      pill
    )

  const variablePicker = (
    <div className="h-full grow">
      <div
        ref={isSupportConstantValue ? triggerRef : null}
        className={cn(
          'h-full',
          isSupportConstantValue && 'flex items-center rounded-lg bg-components-panel-bg py-1 ps-1',
        )}
      >
        {hoveredPill}
      </div>
    </div>
  )

  const resolvedVariablePicker = isSupportConstantValue ? (
    readonly ? (
      variablePicker
    ) : (
      <PopoverTrigger
        nativeButton={false}
        render={variablePicker}
        onClick={handleTriggerReadonlyClick}
      />
    )
  ) : (
    variablePicker
  )

  const triggerContent = (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Composite trigger surface houses inputs/buttons or receives PopoverTrigger semantics when not in constant mode.
    <div
      className={cn(
        className,
        'group/picker-trigger-wrap relative flex!',
        !readonly && 'cursor-pointer',
      )}
      data-testid="var-reference-picker-trigger"
      onClick={() => {
        if (!isConstant || readonly) return
        setControlFocus(Date.now())
      }}
    >
      <>
        {isAddBtnTrigger ? (
          <div>
            <button
              type="button"
              aria-label={t(($) => $['operation.add'], { ns: 'common' })}
              className="rounded-md border-none bg-transparent p-1 select-none hover:bg-state-base-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
              onClick={() => {}}
            >
              <span className="i-ri-add-line size-4 text-text-tertiary" aria-hidden="true" />
            </button>
          </div>
        ) : (
          <div
            ref={!isSupportConstantValue ? triggerRef : null}
            className={cn(
              open || isFocus ? 'border-gray-300' : 'border-gray-100',
              'group/wrap relative flex h-8 w-full items-center',
              !isSupportConstantValue && 'rounded-lg bg-components-input-bg-normal p-1',
              isInTable && 'border-none bg-transparent',
              readonly && 'bg-components-input-bg-disabled',
              isJustShowValue && 'h-6 bg-transparent p-0',
            )}
          >
            {isSupportConstantValue ? (
              // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Isolates TypeSelector clicks inside the composite variable/constant row while closing the variable popup.
              <div
                onClick={(e) => {
                  e.stopPropagation()
                  setOpen(false)
                }}
                className="me-1 flex h-full items-center space-x-1"
              >
                <TypeSelector
                  noLeft
                  trigger={
                    <span className="flex h-8 items-center rounded-lg bg-components-input-bg-normal px-2">
                      <span className="me-1 system-sm-regular text-components-input-text-filled">
                        {varKindTypes.find((item) => item.value === varKindType)?.label}
                      </span>
                      <span
                        aria-hidden="true"
                        className="i-ri-arrow-down-s-line size-4 text-text-quaternary"
                      />
                    </span>
                  }
                  readonly={readonly}
                  value={varKindType}
                  options={varKindTypes}
                  onChange={handleVarKindTypeChange}
                  showChecked
                />
              </div>
            ) : (
              !hasValue && (
                <div className="ms-1.5 me-1">
                  <span
                    aria-hidden
                    className={cn(
                      'i-custom-vender-solid-development-variable-02 h-6 w-6',
                      `size-4 ${readonly ? 'text-components-input-text-disabled' : 'text-components-input-text-placeholder'}`,
                    )}
                  />
                </div>
              )
            )}
            {isConstant ? (
              <ConstantField
                value={
                  schemaWithDynamicSelect?.type === FormTypeEnum.dynamicTreeSelect
                    ? Array.isArray(value)
                      ? value
                      : typeof value === 'string'
                        ? value
                        : ''
                    : typeof value === 'string'
                      ? value
                      : ''
                }
                onChange={
                  onChange as (
                    value: string | number | string[],
                    varKindType: VarKindType,
                    varInfo?: Var,
                  ) => void
                }
                schema={schemaWithDynamicSelect as CredentialFormSchemaSelect}
                readonly={readonly}
                isLoading={isLoading}
                onOpenChange={onConstantFieldOpenChange}
              />
            ) : (
              resolvedVariablePicker
            )}
            {hasValue && !readonly && !isInTable && !isJustShowValue && (
              <button
                type="button"
                aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
                className="group invisible absolute inset-e-1 top-[50%] h-5 translate-y-[-50%] rounded-md border-none bg-transparent p-1 group-hover/wrap:visible hover:bg-state-base-hover"
                onClick={handleClearVar}
              >
                <span
                  aria-hidden="true"
                  className="i-ri-close-line size-3.5 text-text-tertiary group-hover:text-text-secondary"
                />
              </button>
            )}
            {!hasValue && valueTypePlaceHolder && (
              <Badge size="md" className="absolute inset-e-1 top-[50%] translate-y-[-50%]">
                {valueTypePlaceHolder.replace(/\b[a-z]/g, (char) => char.toUpperCase())}
              </Badge>
            )}
          </div>
        )}
        {!readonly && isInTable && (
          <RemoveButton
            className="absolute inset-e-1 top-0.5 hidden group-hover/picker-trigger-wrap:block"
            onClick={() => onRemove?.()}
          />
        )}

        {!hasValue && typePlaceHolder && (
          <Badge size="md" className="absolute inset-e-2 top-1.5">
            {typePlaceHolder}
          </Badge>
        )}
      </>
      <input ref={inputRef} className="sr-only" value={controlFocus} readOnly />
    </div>
  )

  if (!isSupportConstantValue) {
    if (readonly) return triggerContent

    return (
      <PopoverTrigger
        nativeButton={false}
        render={triggerContent}
        onClick={handleTriggerReadonlyClick}
      />
    )
  }

  return triggerContent
}

export default VarReferencePickerTrigger
