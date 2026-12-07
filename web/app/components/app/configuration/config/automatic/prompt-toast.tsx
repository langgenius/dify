import { cn } from '@langgenius/dify-ui/cn'
import { useBoolean } from 'ahooks'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { Markdown } from '@/app/components/base/markdown'
import s from './style.module.css'

type Props = Readonly<{
  message: string
  className?: string
}>
const PromptToast = ({ message, className }: Props) => {
  const { t } = useTranslation(['appGeneration'])
  const [isFold, { toggle: toggleFold }] = useBoolean(false)
  // const message = `
  // list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1
  // # h1
  // **strong text**  ~~strikethrough~~

  // * list1list1list1list1list1list1list1list1list1list1list1list1list1list1list1
  // * list2

  // xxxx

  // ## h2
  // \`\`\`python
  // print('Hello, World!')
  // \`\`\`
  //   `
  return (
    <div
      className={cn(
        'rounded-xl border-[0.5px] border-components-panel-border bg-background-section-burn ps-4 shadow-xs',
        className,
      )}
    >
      <div className="my-3 flex h-4 items-center justify-between pe-3">
        <div className="flex items-center space-x-1">
          <span
            aria-hidden="true"
            className="i-ri-sparkling-fill size-3.5 text-components-input-border-active-prompt-1"
          />
          <span className={cn(s.optimizationNoteText, 'system-xs-semibold-uppercase')}>
            {t(($) => $['generate.optimizationNote'], { ns: 'appGeneration' })}
          </span>
        </div>
        <button
          type="button"
          aria-label={t(($) => $['generate.optimizationNote'], { ns: 'appGeneration' })}
          aria-expanded={!isFold}
          className="flex text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={toggleFold}
        >
          <span
            aria-hidden="true"
            className={cn('i-ri-arrow-down-s-line size-4', isFold && '-rotate-90')}
          />
        </button>
      </div>
      {!isFold && (
        <div className="pe-4 pb-4">
          <Markdown className="text-sm!" content={message} />
        </div>
      )}
    </div>
  )
}

export default PromptToast
