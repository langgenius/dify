import { cn } from '@langgenius/dify-ui/cn'

type Props = {
  className?: string
  text: string
  descriptionLineRows: number
}

const Description = ({ className, text, descriptionLineRows }: Props) => {
  return (
    <div
      className={cn(
        'system-xs-regular text-text-tertiary',
        descriptionLineRows === 1
          ? 'h-4 truncate'
          : descriptionLineRows === 2
            ? 'line-clamp-2 h-8'
            : 'line-clamp-3 h-12',
        className,
      )}
      title={text}
    >
      {text}
    </div>
  )
}

export default Description
