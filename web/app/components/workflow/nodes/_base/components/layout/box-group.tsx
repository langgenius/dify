import type { ReactNode } from 'react'
import type { BoxProps } from './box'
import type { GroupProps } from './group'
import { memo } from 'react'
import { Box } from './box'
import { Group } from './group'

export type BoxGroupProps = {
  children?: ReactNode
  boxProps?: Omit<BoxProps, 'children'>
  groupProps?: Omit<GroupProps, 'children'>
}
export const BoxGroup = memo(({ children, boxProps, groupProps }: BoxGroupProps) => {
  return (
    <Box {...boxProps}>
      <Group {...groupProps}>{children}</Group>
    </Box>
  )
})
