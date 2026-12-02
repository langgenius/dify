import { cn } from '@langgenius/dify-ui/cn'
import { useEffect, useEffectEvent, useRef } from 'react'
import { sleep } from '@/utils'

const retryFocusUntilMounted = (tryFocus: () => boolean) => {
  let cancelled = false
  const run = async () => {
    if (cancelled || tryFocus()) return
    await sleep(100)
    await run()
  }
  void run()
  return () => {
    cancelled = true
  }
}

type IProps = {
  'aria-label'?: string
  placeholder?: string
  value: string
  onChange: (e: React.ChangeEvent<HTMLTextAreaElement>) => void
  className?: string
  wrapperClassName?: string
  minHeight?: number
  maxHeight?: number
  autoFocus?: boolean
  controlFocus?: number
  onKeyDown?: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void
  onKeyUp?: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void
}

const AutoHeightTextarea = ({
  'aria-label': ariaLabel,
  ref: outerRef,
  value,
  onChange,
  placeholder,
  className,
  wrapperClassName,
  minHeight = 36,
  maxHeight = 96,
  autoFocus,
  controlFocus,
  onKeyDown,
  onKeyUp,
}: IProps & {
  ref?: React.RefObject<HTMLTextAreaElement>
}) => {
  const innerRef = useRef<HTMLTextAreaElement>(null)
  const ref = outerRef || innerRef

  const doFocus = useEffectEvent(() => {
    if (ref.current) {
      ref.current.setSelectionRange(value.length, value.length)
      ref.current.focus()
      return true
    }
    return false
  })

  useEffect(() => {
    if (autoFocus) return retryFocusUntilMounted(() => doFocus())
  }, [autoFocus])
  useEffect(() => {
    if (controlFocus) return retryFocusUntilMounted(() => doFocus())
  }, [controlFocus])

  return (
    <div className={`relative ${wrapperClassName}`}>
      <div
        className={cn(className, 'invisible overflow-y-auto break-all whitespace-pre-wrap')}
        style={{
          minHeight,
          maxHeight,
          paddingRight: value && value.trim().length > 10000 ? 140 : 130,
        }}
      >
        {!value ? placeholder : value.replace(/\n$/, '\n ')}
      </div>
      <textarea
        ref={ref}
        aria-label={ariaLabel}
        autoFocus={autoFocus}
        className={cn(className, 'absolute inset-0 resize-none overflow-auto')}
        style={{
          paddingRight: value && value.trim().length > 10000 ? 140 : 130,
        }}
        placeholder={placeholder}
        onChange={onChange}
        onKeyDown={onKeyDown}
        onKeyUp={onKeyUp}
        value={value}
      />
    </div>
  )
}

AutoHeightTextarea.displayName = 'AutoHeightTextarea'

export default AutoHeightTextarea
