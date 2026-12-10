import type { Dispatch, ReactNode, RefObject, SetStateAction } from 'react'
import type { OpeningStatement } from '@/app/components/base/features/types'
import type { InputVar } from '@/app/components/workflow/types'
import type { PromptVariable } from '@/models/debug'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogBody,
  DialogClose,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Separator } from '@langgenius/dify-ui/separator'
import { produce } from 'immer'
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ReactSortable } from 'react-sortablejs'
import ConfirmAddVar from '@/app/components/app/configuration/config-prompt/confirm-add-var'
import { getInputKeys } from '@/app/components/base/block-input'
import { useKeyboardSortable } from '@/app/components/base/keyboard-sortable/use-keyboard-sortable'
import PromptEditor from '@/app/components/base/prompt-editor'
import { checkKeys, getNewVar } from '@/utils/var'

type OpeningSettingModalProps = {
  data: OpeningStatement
  onSave: (newState: OpeningStatement) => void
  promptVariables?: PromptVariable[]
  workflowVariables?: InputVar[]
  onAutoAddPromptVariable?: (variable: PromptVariable[]) => void
}

const MAX_QUESTION_NUM = 10

type SuggestedQuestionsEditorProps = {
  questionsLabelId: string
  maxQuestionNum: number
  questions: string[]
  suggestedQuestions: string[]
  setSuggestedQuestions: Dispatch<SetStateAction<string[]>>
  questionInputRefs: RefObject<Array<HTMLInputElement | null>>
  focusID: number | null
  setFocusID: Dispatch<SetStateAction<number | null>>
  deletingID: number | null
  setDeletingID: Dispatch<SetStateAction<number | null>>
  autoFocusQuestionID: number | null
  setAutoFocusQuestionID: Dispatch<SetStateAction<number | null>>
  getHandleProps: ReturnType<typeof useKeyboardSortable<string>>['getHandleProps']
  getItemKey: ReturnType<typeof useKeyboardSortable<string>>['getItemKey']
  isSorting: boolean
  announcement: ReactNode
}

function SuggestedQuestionsEditor({
  questionsLabelId,
  maxQuestionNum,
  questions,
  suggestedQuestions,
  setSuggestedQuestions,
  questionInputRefs,
  focusID,
  setFocusID,
  deletingID,
  setDeletingID,
  autoFocusQuestionID,
  setAutoFocusQuestionID,
  getHandleProps,
  getItemKey,
  isSorting,
  announcement,
}: SuggestedQuestionsEditorProps) {
  const { t } = useTranslation(['appDebug', 'common'])
  const questionList = useMemo(
    () => questions.map((name, index) => ({ id: index, name })),
    [questions],
  )

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-1">
          <div id={questionsLabelId} className="text-sm font-medium text-text-primary">
            {t(($) => $['openingStatement.openingQuestion'], { ns: 'appDebug' })}
          </div>
          <Infotip>
            <InfotipTrigger aria-labelledby={questionsLabelId} />
            <InfotipContent aria-labelledby={questionsLabelId} className="max-w-55">
              {t(($) => $['openingStatement.openingQuestionDescription'], { ns: 'appDebug' })}
            </InfotipContent>
          </Infotip>
        </div>
        <div className="text-xs leading-4.5 font-medium text-text-tertiary">
          {suggestedQuestions.length}/{maxQuestionNum}
        </div>
      </div>
      <Separator decorative variant="gradient" className="my-2 mb-3" />
      {announcement}
      <ReactSortable
        className="space-y-1"
        list={questionList}
        setList={(list) => {
          if (!isSorting && list.some((item, index) => item.name !== suggestedQuestions[index]))
            setSuggestedQuestions(list.map((item) => item.name))
        }}
        disabled={isSorting}
        handle=".handle"
        ghostClass="opacity-50"
        animation={150}
      >
        {questions.map((question, index) => {
          return (
            <div
              className={cn(
                'group relative flex items-center rounded-lg border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg ps-2.5 hover:bg-components-panel-on-panel-item-bg-hover',
                deletingID === index &&
                  'border-components-input-border-destructive bg-state-destructive-hover hover:border-components-input-border-destructive hover:bg-state-destructive-hover',
                focusID === index &&
                  'border-components-input-border-active bg-components-input-bg-active hover:border-components-input-border-active hover:bg-components-input-bg-active',
              )}
              key={getItemKey(index)}
            >
              <IconButton
                {...getHandleProps(index)}
                className="handle shrink-0 cursor-grab aria-pressed:bg-state-accent-hover"
              >
                <span aria-hidden="true" className="i-ri-draggable size-4 text-text-quaternary" />
              </IconButton>
              <input
                ref={(el) => {
                  questionInputRefs.current[index] = el
                }}
                type="input"
                value={question || ''}
                placeholder={
                  t(($) => $['openingStatement.openingQuestionPlaceholder'], {
                    ns: 'appDebug',
                  }) as string
                }
                onChange={(e) => {
                  const value = e.target.value
                  setSuggestedQuestions(
                    suggestedQuestions.map((item, i) => {
                      if (getItemKey(index) === i) return value

                      return item
                    }),
                  )
                }}
                className="h-9 w-full grow cursor-pointer overflow-x-auto rounded-lg border-0 bg-transparent ps-1.5 pe-8 text-sm/9 text-text-secondary focus:outline-hidden"
                onFocus={() => {
                  setFocusID(index)
                  if (autoFocusQuestionID === index) setAutoFocusQuestionID(null)
                }}
                onBlur={() => setFocusID(null)}
              />

              <button
                type="button"
                aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                className="absolute inset-e-1.5 top-1/2 block translate-y-[-50%] rounded-md p-1 text-text-tertiary hover:bg-state-destructive-hover hover:text-text-destructive focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={() => {
                  setSuggestedQuestions(
                    suggestedQuestions.filter((_, i) => getItemKey(index) !== i),
                  )
                }}
                onMouseEnter={() => setDeletingID(index)}
                onMouseLeave={() => setDeletingID(null)}
              >
                <span
                  className="i-ri-delete-bin-line size-3.5"
                  data-testid={`delete-question-${question}`}
                />
              </button>
            </div>
          )
        })}
      </ReactSortable>
      {suggestedQuestions.length < maxQuestionNum && (
        <button
          type="button"
          onClick={() => {
            const nextIndex = suggestedQuestions.length
            setDeletingID(null)
            setAutoFocusQuestionID(nextIndex)
            setSuggestedQuestions([...suggestedQuestions, ''])
          }}
          className="mt-1 flex h-9 w-full items-center gap-2 rounded-lg bg-components-button-tertiary-bg px-3 text-start text-components-button-tertiary-text hover:bg-components-button-tertiary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        >
          <span className="i-ri-add-line size-4" />
          <div className="system-sm-medium text-[13px]">
            {t(($) => $['variableConfig.addOption'], { ns: 'appDebug' })}
          </div>
        </button>
      )}
    </div>
  )
}
const OpeningSettingModal = ({
  data,
  onSave,
  promptVariables = [],
  workflowVariables = [],
  onAutoAddPromptVariable,
}: OpeningSettingModalProps) => {
  const questionsLabelId = useId()

  const { t } = useTranslation(['appDebug', 'common'])
  const [tempValue, setTempValue] = useState(data?.opening_statement || '')
  const [tempSuggestedQuestions, setTempSuggestedQuestions] = useState(
    data.suggested_questions || [],
  )
  const [notIncludeKeys, setNotIncludeKeys] = useState<string[]>([])
  const isSaveDisabled = !tempValue.trim()

  const handleSave = useCallback(
    (ignoreVariablesCheck?: boolean) => {
      // Prevent saving if opening statement is empty
      if (isSaveDisabled) return

      if (!ignoreVariablesCheck) {
        const keys = getInputKeys(tempValue)?.filter((key) => {
          const { isValid } = checkKeys([key], true)
          return isValid
        })
        const promptKeys = promptVariables.map((item) => item.key)
        const workflowVariableKeys = workflowVariables.map((item) => item.variable)
        let notIncludeKeys: string[] = []

        if (promptKeys.length === 0 && workflowVariables.length === 0) {
          if (keys.length > 0) notIncludeKeys = keys
        } else {
          if (workflowVariables.length > 0)
            notIncludeKeys = keys.filter((key) => !workflowVariableKeys.includes(key))
          else notIncludeKeys = keys.filter((key) => !promptKeys.includes(key))
        }

        if (notIncludeKeys.length > 0) {
          setNotIncludeKeys(notIncludeKeys)
          return
        }
      }
      const newOpening = produce(data, (draft) => {
        if (draft) {
          draft.opening_statement = tempValue
          draft.suggested_questions = tempSuggestedQuestions
        }
      })
      onSave(newOpening)
    },
    [
      data,
      onSave,
      promptVariables,
      workflowVariables,
      tempSuggestedQuestions,
      tempValue,
      isSaveDisabled,
    ],
  )

  const cancelAutoAddVar = useCallback(() => {
    setNotIncludeKeys([])
    handleSave(true)
  }, [handleSave])

  const autoAddVar = useCallback(() => {
    onAutoAddPromptVariable?.(notIncludeKeys.map((key) => getNewVar(key, 'string')))
    setNotIncludeKeys([])
    handleSave(true)
  }, [handleSave, notIncludeKeys, onAutoAddPromptVariable])

  const [focusID, setFocusID] = useState<number | null>(null)
  const [deletingID, setDeletingID] = useState<number | null>(null)
  const [autoFocusQuestionID, setAutoFocusQuestionID] = useState<number | null>(null)
  const questionInputRefs = useRef<Array<HTMLInputElement | null>>([])

  useEffect(() => {
    if (autoFocusQuestionID !== null) questionInputRefs.current[autoFocusQuestionID]?.focus()
  }, [autoFocusQuestionID])
  const openerPlaceholder = (
    <span className="block wrap-break-word whitespace-pre-wrap">
      {t(($) => $['openingStatement.placeholderLine1'], { ns: 'appDebug' })}
      <br />
      {t(($) => $['openingStatement.placeholderLine2'], {
        ns: 'appDebug',
        variable: '{{variable}}',
      })}
    </span>
  )

  const {
    items: questions,
    getHandleProps,
    getItemKey,
    isSorting,
    announcement,
  } = useKeyboardSortable({
    items: tempSuggestedQuestions,
    onChange: setTempSuggestedQuestions,
    getItemLabel: (item) => item,
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['feature.conversationOpener.title'], { ns: 'appDebug' })}
        </DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody className="space-y-4">
        <div data-testid="opener-input-section" className="py-2">
          <div className="mb-3 text-sm font-medium text-text-primary">
            {t(($) => $['openingStatement.editorTitle'], { ns: 'appDebug' })}
          </div>
          <div className="relative min-h-20 rounded-lg bg-components-input-bg-normal px-3 py-2">
            <PromptEditor
              value={tempValue}
              onChange={setTempValue}
              placeholder={openerPlaceholder}
              placeholderClassName="break-words whitespace-pre-wrap pr-8"
              variableBlock={{
                show: true,
                variables: [
                  // Prompt variables
                  ...promptVariables.map((item) => ({
                    name: item.name || item.key,
                    value: item.key,
                  })),
                  // Workflow variables
                  ...workflowVariables.map((item) => ({
                    name: item.variable,
                    value: item.variable,
                  })),
                ],
              }}
            />
          </div>
        </div>
        <div data-testid="opener-questions-section" className="py-2">
          <SuggestedQuestionsEditor
            questionsLabelId={questionsLabelId}
            maxQuestionNum={MAX_QUESTION_NUM}
            questions={questions}
            suggestedQuestions={tempSuggestedQuestions}
            setSuggestedQuestions={setTempSuggestedQuestions}
            questionInputRefs={questionInputRefs}
            focusID={focusID}
            setFocusID={setFocusID}
            deletingID={deletingID}
            setDeletingID={setDeletingID}
            autoFocusQuestionID={autoFocusQuestionID}
            setAutoFocusQuestionID={setAutoFocusQuestionID}
            getHandleProps={getHandleProps}
            getItemKey={getItemKey}
            isSorting={isSorting}
            announcement={announcement}
          />
        </div>
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button variant="primary" onClick={() => handleSave()} disabled={isSaveDisabled}>
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </DialogFooter>
      {notIncludeKeys.length > 0 && (
        <ConfirmAddVar
          varNameArr={notIncludeKeys}
          onConfirm={autoAddVar}
          onCancel={cancelAutoAddVar}
          onHide={() => setNotIncludeKeys([])}
        />
      )}
    </>
  )
}

export default OpeningSettingModal
