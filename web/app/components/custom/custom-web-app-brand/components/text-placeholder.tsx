import { cn } from '@langgenius/dify-ui/cn'

function TextPlaceholder({ className }: { className: string }) {
  return (
    // oxlint-disable-next-line dify/no-handwritten-skeleton -- Stands for text in an illustration of an app; nothing is loading.
    <div className={cn('h-2 rounded-xs bg-text-quaternary opacity-20', className)} />
  )
}

export default TextPlaceholder
