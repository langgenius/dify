'use client'
import { Alert, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { memo } from 'react'

type Props = {
  className?: string
  title: string
  errorMsg?: string
}

const ErrorMessage = ({ className, title, errorMsg }: Props) => {
  return (
    <Alert type="error" className={className}>
      <AlertTitle>{title}</AlertTitle>
      {errorMsg && <AlertDescription>{errorMsg}</AlertDescription>}
    </Alert>
  )
}
export default memo(ErrorMessage)
