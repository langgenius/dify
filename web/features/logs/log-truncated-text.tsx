import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { showOnlyWhenTruncated } from './log-table-utils'

export function LogTruncatedText({ value, className }: { value: string; className?: string }) {
  return (
    <Tooltip onOpenChange={showOnlyWhenTruncated}>
      <TooltipTrigger
        render={<span className={cn('block min-w-0 truncate', className)}>{value}</span>}
      />
      <TooltipContent>
        <div className="max-h-[50dvh] overflow-y-auto wrap-anywhere">{value}</div>
      </TooltipContent>
    </Tooltip>
  )
}
