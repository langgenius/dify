import type { JSX } from 'react'
import type {
  ContextBlockType,
  CurrentBlockType,
  ErrorMessageBlockType,
  ExternalToolBlockType,
  HistoryBlockType,
  LastRunBlockType,
  QueryBlockType,
  RequestURLBlockType,
  VariableBlockType,
  WorkflowVariableBlockType,
} from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { $insertNodes } from 'lexical'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { VarType } from '@/app/components/workflow/types'
import { INSERT_CONTEXT_BLOCK_COMMAND } from '../context-block/commands'
import { $createCustomTextNode } from '../custom-text/node'
import { INSERT_HISTORY_BLOCK_COMMAND } from '../history-block/commands'
import { INSERT_QUERY_BLOCK_COMMAND } from '../query-block/commands'
import { INSERT_REQUEST_URL_BLOCK_COMMAND } from '../request-url-block/commands'
import { INSERT_VARIABLE_VALUE_BLOCK_COMMAND } from '../variable-block/commands'

export type PickerMenuOption =
  | {
      kind: 'prompt'
      key: string
      group: string
      title: string
      icon: JSX.Element
      disabled: boolean
      onSelect: () => void
    }
  | {
      kind: 'variable'
      key: string
      group: string
      title: string
      icon: JSX.Element
      extraElement?: JSX.Element
      disabled: boolean
      onSelect: () => void
    }

export const usePromptOptions = (
  contextBlock?: ContextBlockType,
  queryBlock?: QueryBlockType,
  historyBlock?: HistoryBlockType,
  requestURLBlock?: RequestURLBlockType,
): PickerMenuOption[] => {
  const { t } = useTranslation(['common'])
  const [editor] = useLexicalComposerContext()

  const promptOptions: PickerMenuOption[] = []
  if (contextBlock?.show) {
    const title = t(($) => $['promptEditor.context.item.title'], { ns: 'common' })
    promptOptions.push({
      kind: 'prompt',
      key: title,
      group: 'prompt context',
      title,
      icon: (
        <span aria-hidden className="i-custom-vender-solid-files-file-05 size-4 text-[#6938EF]" />
      ),
      disabled: !contextBlock.selectable,
      onSelect: () => {
        if (!contextBlock.selectable) return
        editor.dispatchCommand(INSERT_CONTEXT_BLOCK_COMMAND, undefined)
      },
    })
  }

  if (queryBlock?.show) {
    const title = t(($) => $['promptEditor.query.item.title'], { ns: 'common' })
    promptOptions.push({
      kind: 'prompt',
      key: title,
      group: 'prompt query',
      title,
      icon: (
        <span
          aria-hidden
          className="i-custom-vender-solid-users-user-edit-02 size-4 text-[#FD853A]"
        />
      ),
      disabled: !queryBlock.selectable,
      onSelect: () => {
        if (!queryBlock.selectable) return
        editor.dispatchCommand(INSERT_QUERY_BLOCK_COMMAND, undefined)
      },
    })
  }

  if (requestURLBlock?.show) {
    const title = t(($) => $['promptEditor.requestURL.item.title'], { ns: 'common' })
    promptOptions.push({
      kind: 'prompt',
      key: title,
      group: 'request URL',
      title,
      icon: (
        <span
          aria-hidden="true"
          className="i-ri-global-line size-4 text-util-colors-violet-violet-600"
        />
      ),
      disabled: !requestURLBlock.selectable,
      onSelect: () => {
        if (!requestURLBlock.selectable) return
        editor.dispatchCommand(INSERT_REQUEST_URL_BLOCK_COMMAND, undefined)
      },
    })
  }

  if (historyBlock?.show) {
    const title = t(($) => $['promptEditor.history.item.title'], { ns: 'common' })
    promptOptions.push({
      kind: 'prompt',
      key: title,
      group: 'prompt history',
      title,
      icon: (
        <span
          aria-hidden
          className="i-custom-vender-solid-general-message-clock-circle size-4 text-[#DD2590]"
        />
      ),
      disabled: !historyBlock.selectable,
      onSelect: () => {
        if (!historyBlock.selectable) return
        editor.dispatchCommand(INSERT_HISTORY_BLOCK_COMMAND, undefined)
      },
    })
  }

  return promptOptions
}

export const useVariableOptions = (
  variableBlock?: VariableBlockType,
  queryString?: string,
): PickerMenuOption[] => {
  const { t } = useTranslation(['common'])
  const [editor] = useLexicalComposerContext()

  if (!variableBlock?.show) return []

  const baseOptions: PickerMenuOption[] = (variableBlock.variables ?? []).map((item) => ({
    kind: 'variable',
    key: item.value,
    group: 'prompt variable',
    title: item.value,
    icon: (
      <span
        aria-hidden
        className="i-custom-vender-line-development-brackets-x size-3.5 text-text-accent"
      />
    ),
    disabled: false,
    onSelect: () => {
      editor.dispatchCommand(INSERT_VARIABLE_VALUE_BLOCK_COMMAND, `{{${item.value}}}`)
    },
  }))

  const filteredOptions = queryString
    ? baseOptions.filter((option) => option.key.toLowerCase().includes(queryString.toLowerCase()))
    : baseOptions

  const addTitle = t(($) => $['promptEditor.variable.modal.add'], { ns: 'common' })
  const addOption: PickerMenuOption = {
    kind: 'variable',
    key: addTitle,
    group: 'prompt variable',
    title: addTitle,
    icon: (
      <span
        aria-hidden
        className="i-custom-vender-line-development-brackets-x size-3.5 text-text-accent"
      />
    ),
    disabled: false,
    onSelect: () => {
      editor.update(() => {
        const prefixNode = $createCustomTextNode('{{')
        const suffixNode = $createCustomTextNode('}}')
        $insertNodes([prefixNode, suffixNode])
        prefixNode.select()
      })
    },
  }

  return [...filteredOptions, addOption]
}

export const useExternalToolOptions = (
  externalToolBlockType?: ExternalToolBlockType,
  queryString?: string,
): PickerMenuOption[] => {
  const { t } = useTranslation(['common'])
  const [editor] = useLexicalComposerContext()

  if (!externalToolBlockType?.show) return []

  const baseToolOptions: PickerMenuOption[] = (externalToolBlockType.externalTools ?? []).map(
    (item) => ({
      kind: 'variable',
      key: item.name,
      group: 'external tool',
      title: item.name,
      icon: <AppIcon size="xs" className="size-3.5" icon={item} />,
      extraElement: <span className="text-xs text-text-tertiary">{item.variableName}</span>,
      disabled: false,
      onSelect: () => {
        editor.dispatchCommand(INSERT_VARIABLE_VALUE_BLOCK_COMMAND, `{{${item.variableName}}}`)
      },
    }),
  )

  const filteredOptions = queryString
    ? baseToolOptions.filter((option) =>
        option.key.toLowerCase().includes(queryString.toLowerCase()),
      )
    : baseToolOptions

  const addTitle = t(($) => $['promptEditor.variable.modal.addTool'], { ns: 'common' })
  const addOption: PickerMenuOption = {
    kind: 'variable',
    key: addTitle,
    group: 'external tool',
    title: addTitle,
    icon: (
      <span
        aria-hidden
        className="i-custom-vender-solid-general-tool-03 size-3.5 text-text-accent"
      />
    ),
    extraElement: (
      <span
        aria-hidden
        className="i-custom-vender-line-arrows-arrow-up-right size-3 text-text-tertiary"
      />
    ),
    disabled: false,
    onSelect: () => {
      externalToolBlockType.onAddExternalTool?.((name) => {
        editor.dispatchCommand(INSERT_VARIABLE_VALUE_BLOCK_COMMAND, `{{${name}}}`)
      })
    },
  }

  return [...filteredOptions, addOption]
}

export const useOptions = (
  contextBlock?: ContextBlockType,
  queryBlock?: QueryBlockType,
  historyBlock?: HistoryBlockType,
  variableBlock?: VariableBlockType,
  externalToolBlockType?: ExternalToolBlockType,
  workflowVariableBlockType?: WorkflowVariableBlockType,
  requestURLBlock?: RequestURLBlockType,
  currentBlockType?: CurrentBlockType,
  errorMessageBlockType?: ErrorMessageBlockType,
  lastRunBlockType?: LastRunBlockType,
  queryString?: string,
) => {
  const promptOptions = usePromptOptions(contextBlock, queryBlock, historyBlock, requestURLBlock)
  const variableOptions = useVariableOptions(variableBlock, queryString)
  const externalToolOptions = useExternalToolOptions(externalToolBlockType, queryString)

  const workflowVariableOptions = (() => {
    if (!workflowVariableBlockType?.show) return []
    const res = [
      ...(workflowVariableBlockType.selectableVariables ??
        workflowVariableBlockType.variables ??
        []),
    ]
    if (errorMessageBlockType?.show && res.findIndex((v) => v.nodeId === 'error_message') === -1) {
      res.unshift({
        nodeId: 'error_message',
        title: 'error_message',
        isFlat: true,
        vars: [{ variable: 'error_message', type: VarType.string }],
      })
    }
    if (lastRunBlockType?.show && res.findIndex((v) => v.nodeId === 'last_run') === -1) {
      res.unshift({
        nodeId: 'last_run',
        title: 'last_run',
        isFlat: true,
        vars: [{ variable: 'last_run', type: VarType.object }],
      })
    }
    if (currentBlockType?.show && res.findIndex((v) => v.nodeId === 'current') === -1) {
      const title = currentBlockType.generatorType === 'prompt' ? 'current_prompt' : 'current_code'
      res.unshift({
        nodeId: 'current',
        title,
        isFlat: true,
        vars: [{ variable: 'current', type: VarType.string }],
      })
    }
    return res
  })()

  return {
    workflowVariableOptions,
    allFlattenOptions: [...promptOptions, ...variableOptions, ...externalToolOptions],
  }
}
