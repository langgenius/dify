import type { ReactNode } from 'react'
import type { SliceProps } from './type'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMergedRefs } from '@langgenius/dify-ui/use-merged-refs'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SliceContainer, SliceContent, SliceDivider, SliceLabel } from './shared'

type EditSliceProps = SliceProps<{
  label: ReactNode
  onDelete: () => void
  deleteDisabled?: boolean
  labelClassName?: string
  labelInnerClassName?: string
  contentClassName?: string
  showDivider?: boolean
  actionPlacement?: 'inside' | 'overhang'
}>

export const EditSlice = (props: EditSliceProps) => {
  const { t } = useTranslation(['common'])
  const {
    ref,
    label,
    className,
    text,
    onDelete,
    deleteDisabled = false,
    labelClassName,
    labelInnerClassName,
    contentClassName,
    showDivider = true,
    actionPlacement = 'inside',
    onFocus,
    onBlur,
    onKeyDown,
    ...rest
  } = props
  const [delBtnShow, setDelBtnShow] = useState(false)
  const [isDelBtnHover, setIsDelBtnHover] = useState(false)
  const containerRef = useRef<HTMLSpanElement | null>(null)
  const mergedRef = useMergedRefs(containerRef, ref)

  useEffect(() => {
    const node = containerRef.current
    if (!node) return

    const handleMouseEnter = () => setDelBtnShow(true)
    const handleMouseLeave = () => {
      setDelBtnShow(false)
      setIsDelBtnHover(false)
    }

    node.addEventListener('mouseenter', handleMouseEnter)
    node.addEventListener('mouseleave', handleMouseLeave)
    return () => {
      node.removeEventListener('mouseenter', handleMouseEnter)
      node.removeEventListener('mouseleave', handleMouseLeave)
    }
  }, [])

  const isDestructive = !deleteDisabled && delBtnShow && isDelBtnHover

  return (
    <SliceContainer
      {...rest}
      ref={mergedRef}
      className={cn('relative me-0 block', className)}
      onFocus={(e) => {
        setDelBtnShow(true)
        onFocus?.(e)
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) {
          setDelBtnShow(false)
          setIsDelBtnHover(false)
        }
        onBlur?.(e)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && delBtnShow) {
          e.stopPropagation()
          setDelBtnShow(false)
          setIsDelBtnHover(false)
        }
        onKeyDown?.(e)
      }}
    >
      <span className="line-clamp-4 block">
        <SliceLabel
          className={cn(
            isDestructive && 'bg-state-destructive-solid! text-text-primary-on-surface!',
            labelClassName,
          )}
          labelInnerClassName={labelInnerClassName}
        >
          {label}
        </SliceLabel>
        <SliceContent
          className={cn(isDestructive && 'bg-state-destructive-hover-alt!', contentClassName)}
        >
          {text}
        </SliceContent>
        {showDivider && (
          <SliceDivider className={cn(isDestructive && 'bg-state-destructive-hover-alt!')} />
        )}
      </span>
      {delBtnShow && (
        <span
          className={cn(
            'absolute top-2.5 z-10 inline-flex -translate-y-1/2 items-center justify-center rounded-lg bg-components-actionbar-bg p-1 shadow',
            actionPlacement === 'overhang' ? '-inset-e-3' : 'inset-e-0',
          )}
          onMouseEnter={() => setIsDelBtnHover(true)}
          onMouseLeave={() => setIsDelBtnHover(false)}
        >
          <IconButton
            aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
            variant="ghost"
            tone="destructive"
            disabled={deleteDisabled}
            className={cn(
              'rounded-lg',
              !deleteDisabled && 'bg-state-destructive-hover hover:bg-state-destructive-hover',
            )}
            onClick={(e) => {
              e.stopPropagation()
              onDelete()
              setDelBtnShow(false)
              setIsDelBtnHover(false)
            }}
          >
            <span aria-hidden className="i-ri-delete-bin-line size-4" />
          </IconButton>
        </span>
      )}
    </SliceContainer>
  )
}
