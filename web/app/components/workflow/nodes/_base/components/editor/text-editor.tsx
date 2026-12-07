'use client'
import type { FC, JSX } from 'react'
import { useBoolean } from 'ahooks'
import { memo, useCallback } from 'react'
import Base from './base'

type Props = Readonly<{
  value: string
  onChange: (value: string) => void
  title: JSX.Element | string
  headerRight?: JSX.Element
  minHeight?: number
  onBlur?: () => void
  placeholder?: string
  readonly?: boolean
  isInNode?: boolean
}>

const TextEditor: FC<Props> = ({
  value,
  onChange,
  title,
  headerRight,
  minHeight,
  onBlur,
  placeholder,
  readonly,
  isInNode,
}) => {
  const [isFocus, { setTrue: setIsFocus, setFalse: setIsNotFocus }] = useBoolean(false)

  const handleBlur = useCallback(() => {
    setIsNotFocus()
    onBlur?.()
  }, [setIsNotFocus, onBlur])

  return (
    <div>
      <Base
        title={title}
        value={value}
        headerRight={headerRight}
        isFocus={isFocus}
        minHeight={minHeight}
        isInNode={isInNode}
      >
        <textarea
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onFocus={setIsFocus}
          onBlur={handleBlur}
          className="h-full w-full resize-none border-none bg-transparent px-3 text-[13px] leading-4.5 font-normal text-text-primary placeholder:text-components-input-text-placeholder focus:outline-hidden"
          placeholder={placeholder}
          readOnly={readonly}
        />
      </Base>
    </div>
  )
}
export default memo(TextEditor)
