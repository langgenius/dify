import type { FC } from 'react'
import type { OnSend } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { Separator } from '@langgenius/dify-ui/separator'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type TryToAskProps = {
  suggestedQuestions: string[]
  onSend: OnSend
}
const TryToAsk: FC<TryToAskProps> = ({ suggestedQuestions, onSend }) => {
  const { t } = useTranslation(['appDebug'])

  return (
    <div className="mb-2 py-2">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <Separator decorative variant="gradient" className="my-2 w-auto grow rotate-180" />
        <div className="shrink-0 system-xs-medium-uppercase text-text-tertiary">
          {t(($) => $['feature.suggestedQuestionsAfterAnswer.tryToAsk'], { ns: 'appDebug' })}
        </div>
        <Separator decorative variant="gradient" className="my-2 w-auto grow" />
      </div>
      <div className="flex flex-wrap justify-center">
        {suggestedQuestions.map((suggestQuestion, index) => (
          <Button
            size="small"
            key={index}
            variant="secondary-accent"
            className="pointer-events-auto me-1 mb-1 last:me-0"
            onClick={() => {
              void onSend(suggestQuestion)
            }}
          >
            {suggestQuestion}
          </Button>
        ))}
      </div>
    </div>
  )
}

export default memo(TryToAsk)
