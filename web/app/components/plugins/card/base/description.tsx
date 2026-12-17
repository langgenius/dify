import { cn } from '@langgenius/dify-ui/cn'
import { useMemo } from 'react'

type Props = {
  className?: string
  text: string
  descriptionLineRows: number
}

const Description = ({ className, text, descriptionLineRows }: Props) => {
  const lineClassName = useMemo(() => {
    if (descriptionLineRows === 1) return 'h-4 truncate'
    else if (descriptionLineRows === 2) return 'h-8 line-clamp-2'
    else return 'h-12 line-clamp-3'
  }, [descriptionLineRows])
  return (
    <div
      className={cn('system-xs-regular text-text-tertiary', lineClassName, className)}
      title={text}
    >
      {text}
    </div>
  )
}

export default Description
