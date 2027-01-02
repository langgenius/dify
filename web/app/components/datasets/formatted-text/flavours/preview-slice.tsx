import type { ReactNode } from 'react'
import type { SliceProps } from './type'
import { SliceContainer, SliceContent, SliceDivider, SliceLabel } from './shared'

type PreviewSliceProps = SliceProps<{
  label: ReactNode
  labelInnerClassName?: string
  dividerClassName?: string
}>

export const PreviewSlice = (props: PreviewSliceProps) => {
  const { label, className, text, labelInnerClassName, dividerClassName, ...rest } = props
  return (
    <SliceContainer {...rest} className={className}>
      <SliceLabel labelInnerClassName={labelInnerClassName}>{label}</SliceLabel>
      <SliceContent>{text}</SliceContent>
      <SliceDivider className={dividerClassName} />
    </SliceContainer>
  )
}
