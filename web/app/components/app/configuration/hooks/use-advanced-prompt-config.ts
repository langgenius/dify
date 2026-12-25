import type { ConfigurationAppMode } from './configuration-lifecycle/types'
import type { FormValue } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type {
  ChatPromptConfig,
  CompletionPromptConfig,
  ConversationHistoriesRole,
  PromptItem,
} from '@/models/debug'
import { clone } from 'es-toolkit/object'
import { produce } from 'immer'
import { useCallback, useMemo, useState } from 'react'
import {
  checkHasContextBlock,
  checkHasHistoryBlock,
  checkHasQueryBlock,
  PRE_PROMPT_PLACEHOLDER_TEXT,
} from '@/app/components/base/prompt-editor/constants'
import { DEFAULT_CHAT_PROMPT_CONFIG, DEFAULT_COMPLETION_PROMPT_CONFIG } from '@/config'
import { PromptMode } from '@/models/debug'
import { fetchPromptTemplate } from '@/service/debug'
import { ModelModeType } from '@/types/app'

const EMPTY_ADVANCED_PROMPT: PromptItem[] = []

type Param = {
  appMode?: ConfigurationAppMode
  modelModeType: ModelModeType
  modelName: string
  promptMode: PromptMode
  prePrompt: string
  onUserChangedPrompt: () => void
  hasSetDataSet: boolean
  completionParams: FormValue
  setCompletionParams: (params: FormValue) => void
  setStop: (stop: string[]) => void
}

const useAdvancedPromptConfig = ({
  appMode,
  modelModeType,
  modelName,
  promptMode,
  prePrompt,
  onUserChangedPrompt,
  hasSetDataSet,
  completionParams,
  setCompletionParams,
  setStop,
}: Param) => {
  const isAdvancedPrompt = promptMode === PromptMode.advanced
  const [chatPromptConfig, setChatPromptConfig] = useState<ChatPromptConfig>(() =>
    clone(DEFAULT_CHAT_PROMPT_CONFIG),
  )
  const [completionPromptConfig, setCompletionPromptConfig] = useState<CompletionPromptConfig>(() =>
    clone(DEFAULT_COMPLETION_PROMPT_CONFIG),
  )

  const currentAdvancedPrompt = !isAdvancedPrompt
    ? EMPTY_ADVANCED_PROMPT
    : modelModeType === ModelModeType.chat
      ? chatPromptConfig.prompt
      : completionPromptConfig.prompt

  const setCurrentAdvancedPrompt = useCallback(
    (prompt: PromptItem | PromptItem[], isUserChanged?: boolean) => {
      if (!isAdvancedPrompt) return

      if (modelModeType === ModelModeType.chat) {
        setChatPromptConfig({
          ...chatPromptConfig,
          prompt: prompt as PromptItem[],
        })
      } else {
        setCompletionPromptConfig({
          ...completionPromptConfig,
          prompt: prompt as PromptItem,
        })
      }
      if (isUserChanged) onUserChangedPrompt()
    },
    [
      chatPromptConfig,
      completionPromptConfig,
      isAdvancedPrompt,
      modelModeType,
      onUserChangedPrompt,
    ],
  )

  const setConversationHistoriesRole = useCallback(
    (conversationHistoriesRole: ConversationHistoriesRole) => {
      setCompletionPromptConfig({
        ...completionPromptConfig,
        conversation_histories_role: conversationHistoriesRole,
      })
    },
    [completionPromptConfig],
  )

  const hasContextBlock = !isAdvancedPrompt
    ? checkHasContextBlock(prePrompt)
    : modelModeType === ModelModeType.chat
      ? chatPromptConfig.prompt.some((p) => checkHasContextBlock(p.text))
      : checkHasContextBlock(completionPromptConfig.prompt?.text)
  const hasHistoryBlock =
    isAdvancedPrompt && modelModeType !== ModelModeType.chat
      ? checkHasHistoryBlock(completionPromptConfig.prompt?.text)
      : false
  const hasQueryBlock = !isAdvancedPrompt
    ? false
    : modelModeType === ModelModeType.chat
      ? chatPromptConfig.prompt.some((p) => checkHasQueryBlock(p.text))
      : checkHasQueryBlock(completionPromptConfig.prompt?.text)

  const hasSetBlockStatus = useMemo(
    () => ({
      context: hasContextBlock,
      history: hasHistoryBlock,
      query: hasQueryBlock,
    }),
    [hasContextBlock, hasHistoryBlock, hasQueryBlock],
  )

  /* prompt: simple to advanced process, or chat model to completion model
   * 1. migrate prompt
   * 2. change promptMode to advanced
   */
  const migrateToDefaultPrompt = useCallback(
    async (isMigrateToCompetition?: boolean, toModelModeType?: ModelModeType) => {
      const mode = modelModeType
      const toReplacePrePrompt = prePrompt || ''
      if (!appMode) return

      if (!isAdvancedPrompt) {
        const { chat_prompt_config, completion_prompt_config, stop } = await fetchPromptTemplate({
          appMode,
          mode,
          modelName,
          hasSetDataSet,
        })
        if (modelModeType === ModelModeType.chat) {
          if (!chat_prompt_config) return
          const newPromptConfig = produce(chat_prompt_config, (draft) => {
            draft.prompt = draft.prompt.map((p) => {
              return {
                ...p,
                text: p.text.replace(PRE_PROMPT_PLACEHOLDER_TEXT, toReplacePrePrompt),
              }
            })
          })
          setChatPromptConfig(newPromptConfig)
        } else {
          if (!completion_prompt_config) return
          const newPromptConfig = produce(completion_prompt_config, (draft) => {
            draft.prompt.text = draft.prompt.text.replace(
              PRE_PROMPT_PLACEHOLDER_TEXT,
              toReplacePrePrompt,
            )
          })
          setCompletionPromptConfig(newPromptConfig)
          setCompletionParams({
            ...completionParams,
            stop,
          })
        }
        return
      }

      if (isMigrateToCompetition) {
        const { completion_prompt_config, chat_prompt_config, stop } = await fetchPromptTemplate({
          appMode,
          mode: toModelModeType as ModelModeType,
          modelName,
          hasSetDataSet,
        })

        if (toModelModeType === ModelModeType.completion) {
          if (!completion_prompt_config) return
          const newPromptConfig = produce(completion_prompt_config, (draft) => {
            if (!completionPromptConfig.prompt?.text)
              draft.prompt.text = draft.prompt.text.replace(
                PRE_PROMPT_PLACEHOLDER_TEXT,
                toReplacePrePrompt,
              )
            else
              draft.prompt.text = completionPromptConfig.prompt?.text.replace(
                PRE_PROMPT_PLACEHOLDER_TEXT,
                toReplacePrePrompt,
              )

            if (
              (appMode === 'agent-chat' || appMode === 'chat') &&
              completionPromptConfig.conversation_histories_role.assistant_prefix &&
              completionPromptConfig.conversation_histories_role.user_prefix
            )
              draft.conversation_histories_role = completionPromptConfig.conversation_histories_role
          })
          setCompletionPromptConfig(newPromptConfig)
          if (!completionParams.stop || completionParams.stop.length === 0) {
            setCompletionParams({
              ...completionParams,
              stop,
            })
          }
          setStop(stop) // switch mode's params is async. It may override the stop value.
        } else {
          if (!chat_prompt_config) return
          const newPromptConfig = produce(chat_prompt_config, (draft) => {
            draft.prompt = draft.prompt.map((p) => {
              return {
                ...p,
                text: p.text.replace(PRE_PROMPT_PLACEHOLDER_TEXT, toReplacePrePrompt),
              }
            })
          })
          setChatPromptConfig(newPromptConfig)
        }
      }
    },
    [
      appMode,
      completionParams,
      completionPromptConfig.conversation_histories_role,
      completionPromptConfig.prompt,
      hasSetDataSet,
      isAdvancedPrompt,
      modelModeType,
      modelName,
      prePrompt,
      setCompletionParams,
      setStop,
    ],
  )

  return useMemo(
    () => ({
      chatPromptConfig,
      setChatPromptConfig,
      completionPromptConfig,
      setCompletionPromptConfig,
      currentAdvancedPrompt,
      setCurrentAdvancedPrompt,
      hasSetBlockStatus,
      setConversationHistoriesRole,
      migrateToDefaultPrompt,
    }),
    [
      chatPromptConfig,
      completionPromptConfig,
      currentAdvancedPrompt,
      setCurrentAdvancedPrompt,
      hasSetBlockStatus,
      setConversationHistoriesRole,
      migrateToDefaultPrompt,
    ],
  )
}

export default useAdvancedPromptConfig
