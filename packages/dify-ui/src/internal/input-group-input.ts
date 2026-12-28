import { cva } from 'class-variance-authority'
import * as React from 'react'
import { textControlGroupInputClassName, textControlLineBySize } from './form-control'

type InputGroupSize = keyof typeof textControlLineBySize

export const InputGroupSizeContext = React.createContext<InputGroupSize>('md')

export const inputGroupInputVariants = cva(textControlGroupInputClassName, {
  variants: {
    size: {
      sm: [textControlLineBySize.sm, 'px-0.75'],
      md: [textControlLineBySize.md, 'px-1'],
      lg: [textControlLineBySize.lg, 'px-1.5'],
    } satisfies Record<InputGroupSize, string[]>,
  },
  defaultVariants: {
    size: 'md',
  },
})
