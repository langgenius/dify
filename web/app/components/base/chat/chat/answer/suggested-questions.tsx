import type { FC } from 'react'
import type { ChatItem } from '../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useChatContextSelector } from '../context'

type SuggestedQuestionsProps = {
  item: ChatItem
}
const SuggestedQuestions: FC<SuggestedQuestionsProps> = ({ item }) => {
  const onSend = useChatContextSelector((value) => value.onSend)
  const readonly = useChatContextSelector((value) => value.readonly)

  const { isOpeningStatement, suggestedQuestions } = item

  if (!isOpeningStatement || !suggestedQuestions?.length) return null

  return (
    <div className="flex flex-wrap">
      {suggestedQuestions
        .filter((q) => !!q && q.trim())
        .map((question, index) => (
          <button
            type="button"
            key={index}
            className={cn(
              'me-1 mt-1 inline-flex max-w-full shrink-0 appearance-none flex-wrap rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-3.5 py-2 text-start system-sm-medium text-components-button-secondary-accent-text shadow-xs last:me-0 hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              readonly && 'pointer-events-none opacity-50',
            )}
            disabled={readonly}
            onClick={() => {
              void onSend?.(question)
            }}
          >
            {question}
          </button>
        ))}
    </div>
  )
}

export default memo(SuggestedQuestions)
