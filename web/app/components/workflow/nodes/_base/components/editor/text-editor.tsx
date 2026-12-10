'use client'
import type { JSX } from 'react'
import { memo, useCallback, useState } from 'react'
import Base from './base'

type Props = {
  value: string
  onChange: (value: string) => void
  title: JSX.Element | string
  headerRight?: JSX.Element
  minHeight?: number
  onBlur?: () => void
  placeholder?: string
  readonly?: boolean
  isInNode?: boolean
}

const TextEditor = ({
  value,
  onChange,
  title,
  headerRight,
  minHeight,
  onBlur,
  placeholder,
  readonly,
  isInNode,
}: Props) => {
  const [isFocus, setIsFocus] = useState(false)

  const handleBlur = useCallback(() => {
    setIsFocus(false)
    onBlur?.()
  }, [onBlur])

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
          onFocus={() => setIsFocus(true)}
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
