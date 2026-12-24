import type { currentVarType } from './panel'
import type { GenRes } from '@/service/debug'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton, iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { noop } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import GetAutomaticResModal from '@/app/components/app/configuration/config/automatic/get-automatic-res'
import GetCodeGeneratorResModal from '@/app/components/app/configuration/config/code-generator/get-code-generator-res'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER } from '@/app/components/base/prompt-editor/plugins/update-block'
import BlockIcon from '@/app/components/workflow/block-icon'
import { getEditorResourceId } from '@/app/components/workflow/editor-resource/resource'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import VariableIconWithColor from '@/app/components/workflow/nodes/_base/components/variable/variable-label/variable-icon-with-color'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { VarInInspectType } from '@/types/workflow'
import useCurrentVars from '../hooks/use-inspect-vars-crud'
import { useNodeDataUpdate } from '../hooks/use-node-data-update'
import { useNodesInteractions } from '../hooks/use-nodes-interactions'
import { useToolIconSources } from '../hooks/use-tool-icon'
import useNodeInfo from '../nodes/_base/hooks/use-node-info'
import { CodeLanguage } from '../nodes/code/types'
import { useStore } from '../store/workflow'
import { BlockEnum } from '../types'
import Empty from './empty'
import styles from './panel.module.css'
import ValueContent from './value-content'

type Props = {
  nodeId: string
  currentNodeVar?: currentVarType
  handleOpenMenu: () => void
  isValueFetching?: boolean
}

const Right = ({ nodeId, currentNodeVar, handleOpenMenu, isValueFetching }: Props) => {
  const { t } = useTranslation(['common', 'workflowDebug', 'appGeneration'])
  const setShowVariableInspectPanel = useStore((s) => s.setShowVariableInspectPanel)
  const setCurrentFocusNodeId = useStore((s) => s.setCurrentFocusNodeId)
  const toolIcons = useToolIconSources(currentNodeVar?.nodeData)
  const isTruncated = currentNodeVar?.var.is_truncated
  const fullContent = currentNodeVar?.var.full_content

  const { resetConversationVar, resetToLastRunVar, editInspectVarValue } = useCurrentVars()

  const handleValueChange = (varId: string, value: any) => {
    if (!currentNodeVar) return
    void editInspectVarValue(currentNodeVar.nodeId, varId, value).catch(noop)
  }

  const resetValue = () => {
    if (!currentNodeVar) return
    void resetToLastRunVar(currentNodeVar.nodeId, currentNodeVar.var.id).catch(noop)
  }

  const handleClose = () => {
    setShowVariableInspectPanel(false)
    setCurrentFocusNodeId('')
  }

  const handleClear = () => {
    if (!currentNodeVar) return
    resetConversationVar(currentNodeVar.var.id)
  }

  const getCopyContent = () => {
    const value = currentNodeVar?.var.value
    if (value === null || value === undefined) return ''

    if (typeof value === 'object') return JSON.stringify(value)

    return String(value)
  }

  const resource = useAtomValue(editorResourceAtom)
  const resourceId = getEditorResourceId(resource)
  const { eventEmitter } = useEventEmitterContextContext()
  const { handleNodeSelect } = useNodesInteractions()
  const { node } = useNodeInfo(nodeId)
  const { handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const blockType = node?.data?.type
  const isCodeBlock = blockType === BlockEnum.Code
  const canShowPromptGenerator = [BlockEnum.LLM, BlockEnum.Code].includes(blockType)
  const promptTemplate = node?.data?.prompt_template
  const llmPromptText = Array.isArray(promptTemplate)
    ? (promptTemplate[0]?.text ?? '')
    : (promptTemplate?.text ?? '')
  const codeText = node?.data?.code
  const currentPrompt = useMemo(() => {
    if (!canShowPromptGenerator) return ''
    if (blockType === BlockEnum.LLM) return llmPromptText

    if (blockType === BlockEnum.Code) return codeText
  }, [canShowPromptGenerator, blockType, llmPromptText, codeText])

  const [isShowPromptGenerator, setIsShowPromptGenerator] = useState(false)
  const handleHidePromptGenerator = useCallback(() => setIsShowPromptGenerator(false), [])
  const handleShowPromptGenerator = useCallback(() => {
    handleNodeSelect(nodeId)
    setIsShowPromptGenerator(true)
  }, [handleNodeSelect, nodeId])

  const handleUpdatePrompt = useCallback(
    (res: GenRes) => {
      // Update only the generated field: `node` does not track interaction state such as selection.
      let data: Record<string, unknown> = {}
      if (blockType === BlockEnum.Code) data = { code: res.modified }
      else if (Array.isArray(promptTemplate)) {
        data = {
          prompt_template: promptTemplate.map((item, index) =>
            index === 0 ? { ...item, text: res.modified } : item,
          ),
        }
      } else if (promptTemplate)
        data = { prompt_template: { ...promptTemplate, text: res.modified } }
      handleNodeDataUpdateWithSyncDraft({ id: nodeId, data })
      eventEmitter?.emit({
        type: PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER,
        instanceId: `${nodeId}-chat-workflow-llm-prompt-editor`,
        payload: res.modified,
      })
      handleHidePromptGenerator()
    },
    [
      handleNodeDataUpdateWithSyncDraft,
      blockType,
      promptTemplate,
      nodeId,
      eventEmitter,
      handleHidePromptGenerator,
    ],
  )

  const displaySchemaType = currentNodeVar?.var.schemaType
    ? `(${currentNodeVar.var.schemaType})`
    : ''

  return (
    <div className={cn('flex h-full flex-col')}>
      {/* header */}
      <div className="flex shrink-0 items-center justify-between gap-1 px-2 pt-2">
        <IconButton
          aria-label={t(($) => $['debug.variableInspect.title'], { ns: 'workflowDebug' })}
          className={styles.menuTrigger}
          onClick={handleOpenMenu}
        >
          <span aria-hidden className="i-ri-menu-line size-4" />
        </IconButton>
        <div className="flex w-0 grow items-center gap-1">
          {currentNodeVar?.var && (
            <>
              {(
                [
                  VarInInspectType.environment,
                  VarInInspectType.conversation,
                  VarInInspectType.system,
                ] as VarInInspectType[]
              ).includes(currentNodeVar.nodeType as VarInInspectType) && (
                <VariableIconWithColor
                  variableCategory={currentNodeVar.nodeType}
                  className="size-4"
                />
              )}
              {currentNodeVar.nodeType !== VarInInspectType.environment &&
                currentNodeVar.nodeType !== VarInInspectType.conversation &&
                currentNodeVar.nodeType !== VarInInspectType.system && (
                  <>
                    <BlockIcon
                      className="shrink-0"
                      type={currentNodeVar.nodeType as BlockEnum}
                      size="xs"
                      {...toolIcons}
                    />
                    <div className="shrink-0 system-sm-regular text-text-secondary">
                      {currentNodeVar.title}
                    </div>
                    <div className="shrink-0 system-sm-regular text-text-quaternary">/</div>
                  </>
                )}
              <div
                title={currentNodeVar.var.name}
                className="truncate system-sm-semibold text-text-secondary"
              >
                {currentNodeVar.var.name}
              </div>
              <div className="ms-1 shrink-0 space-x-2 system-xs-medium text-text-tertiary">
                <span>{`${currentNodeVar.var.value_type}${displaySchemaType}`}</span>
                {isTruncated && (
                  <>
                    <span>·</span>
                    <span>
                      {((fullContent?.size_bytes || 0) / 1024 / 1024).toFixed(1)}
                      MB
                    </span>
                  </>
                )}
              </div>
            </>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {currentNodeVar && (
            <>
              {canShowPromptGenerator && (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <button
                        type="button"
                        aria-label={t(($) => $['generate.optimizePromptTooltip'], {
                          ns: 'appGeneration',
                        })}
                        className="rounded-md p-1 hover:bg-state-accent-active focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                        onClick={handleShowPromptGenerator}
                      >
                        <span
                          aria-hidden
                          className="i-ri-sparkling-fill size-4 text-components-input-border-active-prompt-1"
                        />
                      </button>
                    }
                  />
                  <TooltipContent>
                    {t(($) => $['generate.optimizePromptTooltip'], { ns: 'appGeneration' })}
                  </TooltipContent>
                </Tooltip>
              )}
              {isTruncated && (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <a
                        aria-label={t(($) => $['debug.variableInspect.exportToolTip'], {
                          ns: 'workflowDebug',
                        })}
                        href={fullContent?.download_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={iconButtonVariants({ size: 'md' })}
                      >
                        <span aria-hidden className="i-ri-file-download-fill size-4" />
                      </a>
                    }
                  />
                  <TooltipContent>
                    {t(($) => $['debug.variableInspect.exportToolTip'], { ns: 'workflowDebug' })}
                  </TooltipContent>
                </Tooltip>
              )}
              {!isTruncated && currentNodeVar.var.edited && (
                <Badge>
                  <span
                    aria-hidden
                    className="ms-[2.5px] me-[4.5px] h-0.75 w-0.75 rounded-sm bg-text-accent-secondary"
                  />
                  <span>
                    {t(($) => $['debug.variableInspect.edited'], { ns: 'workflowDebug' })}
                  </span>
                </Badge>
              )}
              {!isTruncated &&
                currentNodeVar.var.edited &&
                currentNodeVar.var.type !== VarInInspectType.conversation && (
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <IconButton
                          aria-label={t(($) => $['debug.variableInspect.reset'], {
                            ns: 'workflowDebug',
                          })}
                          onClick={resetValue}
                        >
                          <span aria-hidden className="i-ri-arrow-go-back-line size-4" />
                        </IconButton>
                      }
                    />
                    <TooltipContent>
                      {t(($) => $['debug.variableInspect.reset'], { ns: 'workflowDebug' })}
                    </TooltipContent>
                  </Tooltip>
                )}
              {!isTruncated &&
                currentNodeVar.var.edited &&
                currentNodeVar.var.type === VarInInspectType.conversation && (
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <IconButton
                          aria-label={t(($) => $['debug.variableInspect.resetConversationVar'], {
                            ns: 'workflowDebug',
                          })}
                          onClick={handleClear}
                        >
                          <span aria-hidden className="i-ri-arrow-go-back-line size-4" />
                        </IconButton>
                      }
                    />
                    <TooltipContent>
                      {t(($) => $['debug.variableInspect.resetConversationVar'], {
                        ns: 'workflowDebug',
                      })}
                    </TooltipContent>
                  </Tooltip>
                )}
              {currentNodeVar.var.value_type !== 'secret' && (
                <CopyFeedback content={getCopyContent()} />
              )}
            </>
          )}
          <IconButton
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            onClick={handleClose}
          >
            <span aria-hidden className="i-ri-close-line size-4" />
          </IconButton>
        </div>
      </div>
      {/* content */}
      <div className="grow p-2">
        {!currentNodeVar?.var && <Empty />}
        {isValueFetching && (
          <div className="flex h-full items-center justify-center">
            <LoadingPlaceholder />
          </div>
        )}
        {currentNodeVar?.var && !isValueFetching && (
          <ValueContent
            key={`${currentNodeVar.nodeId}-${currentNodeVar.var.id}`}
            currentVar={currentNodeVar.var}
            handleValueChange={handleValueChange}
            isTruncated={!!isTruncated}
          />
        )}
      </div>
      {isShowPromptGenerator &&
        (isCodeBlock ? (
          <GetCodeGeneratorResModal
            isShow
            modelMode="chat"
            onClose={handleHidePromptGenerator}
            flowId={resourceId || ''}
            nodeId={nodeId}
            currentCode={currentPrompt}
            codeLanguages={node?.data?.code_languages || CodeLanguage.python3}
            onFinished={handleUpdatePrompt}
          />
        ) : (
          <GetAutomaticResModal
            modelMode="chat"
            isShow
            onClose={handleHidePromptGenerator}
            onFinished={handleUpdatePrompt}
            flowId={resourceId || ''}
            nodeId={nodeId}
            currentPrompt={currentPrompt}
          />
        ))}
    </div>
  )
}

export default Right
