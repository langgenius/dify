import type { ComponentProps, RefObject } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Markdown } from '@/app/components/base/markdown'
import { ChunkingMode } from '@/models/datasets'
type TextValueChange = (value: string) => void

const bareTextareaClassName =
  'w-full min-h-0 resize-none appearance-none border-0 bg-transparent p-0 tracking-[-0.07px] text-text-secondary caret-[#295EFF] outline-hidden -outline-offset-2 outline-state-accent-solid placeholder:text-components-input-text-placeholder focus:outline-2 focus:outline-solid disabled:cursor-not-allowed'

type IAutoResizeTextAreaProps = Omit<
  ComponentProps<'textarea'>,
  'defaultValue' | 'onChange' | 'value'
> & {
  value: string
  onValueChange: TextValueChange
  containerRef: RefObject<HTMLDivElement | null>
  labelRef: RefObject<HTMLDivElement | null>
  focusOnMount?: boolean
}

const AutoResizeTextArea = memo(
  ({
    className,
    placeholder,
    value,
    onValueChange,
    disabled,
    containerRef,
    labelRef,
    focusOnMount,
    ...rest
  }: IAutoResizeTextAreaProps) => {
    const textareaRef = useRef<HTMLTextAreaElement>(null)
    const observerRef = useRef<ResizeObserver>(null)
    const [maxHeight, setMaxHeight] = useState(0)

    useEffect(() => {
      if (focusOnMount && !disabled) textareaRef.current?.focus()
    }, [focusOnMount, disabled])

    useEffect(() => {
      const textarea = textareaRef.current
      if (!textarea) return
      textarea.style.height = 'auto'
      const lineHeight = Number.parseInt(getComputedStyle(textarea).lineHeight)
      const textareaHeight = Math.max(textarea.scrollHeight, lineHeight)
      textarea.style.height = `${textareaHeight}px`
    }, [value])

    useEffect(() => {
      const container = containerRef.current
      const label = labelRef.current
      if (!container || !label) return
      const updateMaxHeight = () => {
        const containerHeight = container.clientHeight
        const labelHeight = label.clientHeight
        const padding = 32
        const space = 12
        const maxHeight = Math.floor((containerHeight - 2 * labelHeight - padding - space) / 2)
        setMaxHeight(maxHeight)
      }
      updateMaxHeight()
      observerRef.current = new ResizeObserver(updateMaxHeight)
      observerRef.current.observe(container)
      return () => {
        observerRef.current?.disconnect()
      }
    }, [containerRef, labelRef])

    return (
      <textarea
        ref={textareaRef}
        className={cn(bareTextareaClassName, className)}
        style={{
          maxHeight,
        }}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onValueChange(event.target.value)}
        disabled={disabled}
        {...rest}
      />
    )
  },
)

AutoResizeTextArea.displayName = 'AutoResizeTextArea'

type IQATextAreaProps = {
  question: string
  answer?: string
  onQuestionChange: TextValueChange
  onAnswerChange?: TextValueChange
  isEditMode?: boolean
}

const QATextArea = memo(
  ({ question, answer, onQuestionChange, onAnswerChange, isEditMode = true }: IQATextAreaProps) => {
    const { t } = useTranslation(['datasetDocuments'])
    const containerRef = useRef<HTMLDivElement>(null)
    const labelRef = useRef<HTMLDivElement>(null)
    const questionLabelId = useId()
    const answerLabelId = useId()

    return (
      <div ref={containerRef} className="h-full overflow-hidden">
        <div
          id={questionLabelId}
          ref={labelRef}
          className="mb-1 text-xs font-medium text-text-tertiary"
        >
          QUESTION
        </div>
        <AutoResizeTextArea
          className="text-sm"
          value={question}
          aria-labelledby={questionLabelId}
          placeholder={t(($) => $['segment.questionPlaceholder'], { ns: 'datasetDocuments' })}
          onValueChange={onQuestionChange}
          disabled={!isEditMode}
          containerRef={containerRef}
          labelRef={labelRef}
        />
        <div id={answerLabelId} className="mt-6 mb-1 text-xs font-medium text-text-tertiary">
          ANSWER
        </div>
        <AutoResizeTextArea
          className="text-sm"
          value={answer ?? ''}
          aria-labelledby={answerLabelId}
          placeholder={t(($) => $['segment.answerPlaceholder'], { ns: 'datasetDocuments' })}
          onValueChange={(value) => onAnswerChange?.(value)}
          disabled={!isEditMode}
          focusOnMount
          containerRef={containerRef}
          labelRef={labelRef}
        />
      </div>
    )
  },
)

QATextArea.displayName = 'QATextArea'

type IChunkContentProps = {
  question: string
  answer?: string
  onQuestionChange: TextValueChange
  onAnswerChange?: TextValueChange
  isEditMode?: boolean
  docForm: ChunkingMode
}

const ChunkContent = ({
  question,
  answer,
  onQuestionChange,
  onAnswerChange,
  isEditMode,
  docForm,
}: IChunkContentProps) => {
  const { t } = useTranslation(['datasetDocuments'])
  const contentTextareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (docForm !== ChunkingMode.qa && isEditMode) contentTextareaRef.current?.focus()
  }, [docForm, isEditMode])

  if (docForm === ChunkingMode.qa) {
    return (
      <QATextArea
        question={question}
        answer={answer}
        onQuestionChange={onQuestionChange}
        onAnswerChange={onAnswerChange}
        isEditMode={isEditMode}
      />
    )
  }

  if (!isEditMode) {
    return (
      <Markdown
        className="size-full text-text-secondary!"
        content={question}
        customDisallowedElements={['input']}
      />
    )
  }

  return (
    <textarea
      ref={contentTextareaRef}
      className={cn(bareTextareaClassName, 'h-full pb-6 system-sm-regular')}
      value={question}
      aria-label={t(($) => $['segment.contentPlaceholder'], { ns: 'datasetDocuments' })}
      placeholder={t(($) => $['segment.contentPlaceholder'], { ns: 'datasetDocuments' })}
      onChange={(event) => onQuestionChange(event.target.value)}
      disabled={!isEditMode}
    />
  )
}

ChunkContent.displayName = 'ChunkContent'

export default memo(ChunkContent)
