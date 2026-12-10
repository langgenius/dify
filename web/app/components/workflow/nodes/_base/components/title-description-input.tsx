import type { Ref } from 'react'
import { memo, useCallback, useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Textarea from 'react-textarea-autosize'
import { isImeComposing } from '@/utils/ime'

type TitleInputProps = {
  value: string
  onBlur: (value: string) => void
}

export const TitleInput = memo(({ value, onBlur }: TitleInputProps) => {
  const { t } = useTranslation(['workflow'])
  const inputId = useId()
  const [localValue, setLocalValue] = useState(value)

  const handleBlur = () => {
    if (!localValue) {
      setLocalValue(value)
      onBlur(value)
      return
    }

    onBlur(localValue)
  }

  const handleChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    setLocalValue(e.target.value)
  }, [])

  const handleKeyDown = useCallback((e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter') return
    if (isImeComposing(e)) return
    e.preventDefault()
    e.currentTarget.blur()
  }, [])

  // Sync local state with incoming collaborative updates so remote title edits appear immediately.
  useEffect(() => {
    void Promise.resolve().then(() => {
      setLocalValue(value)
    })
  }, [value])

  return (
    <div className="me-2 min-w-0 grow">
      <label htmlFor={inputId} className="sr-only">
        {t(($) => $['common.nodeTitle'], { ns: 'workflow' })}
      </label>
      <input
        id={inputId}
        value={localValue}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        className={`h-7 w-full min-w-0 appearance-none rounded-md border border-transparent bg-transparent px-1 system-xl-semibold text-text-primary outline-hidden focus:shadow-xs focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid`}
        placeholder={t(($) => $['common.addTitle'], { ns: 'workflow' })}
        onBlur={handleBlur}
      />
    </div>
  )
})
TitleInput.displayName = 'TitleInput'

type DescriptionInputProps = {
  value: string
  onChange: (value: string) => void
  inputRef?: Ref<HTMLTextAreaElement>
}
export const DescriptionInput = memo(({ value, onChange, inputRef }: DescriptionInputProps) => {
  const { t } = useTranslation(['workflow'])
  const inputId = useId()
  const [focus, setFocus] = useState(false)
  const handleFocus = useCallback(() => {
    setFocus(true)
  }, [])
  const handleBlur = useCallback(() => {
    setFocus(false)
  }, [])

  return (
    <div>
      <label htmlFor={inputId} className="mx-2 mb-1 block system-xs-medium text-text-secondary">
        {t(($) => $['common.nodeDescription'], { ns: 'workflow' })}
      </label>
      <div
        className={`group flex max-h-15 overflow-y-auto rounded-lg bg-components-panel-bg px-2 py-1.25 leading-0 ${focus && 'shadow-xs!'} `}
      >
        <Textarea
          ref={inputRef}
          id={inputId}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          minRows={1}
          onFocus={handleFocus}
          onBlur={handleBlur}
          className={`w-full resize-none appearance-none bg-transparent text-xs leading-4.5 text-text-primary caret-[#295EFF] outline-hidden placeholder:text-text-quaternary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid`}
          placeholder={t(($) => $['common.addDescription'], { ns: 'workflow' })}
        />
      </div>
    </div>
  )
})
DescriptionInput.displayName = 'DescriptionInput'
