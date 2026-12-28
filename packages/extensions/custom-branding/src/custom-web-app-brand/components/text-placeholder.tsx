import { cn } from '@langgenius/dify-ui/cn'

function TextPlaceholder({ className }: { className: string }) {
  return <div className={cn('h-2 rounded-xs bg-text-quaternary opacity-20', className)} />
}

export default TextPlaceholder
