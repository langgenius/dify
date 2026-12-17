import { iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function IconButtonLinkDemo() {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <a
            href="https://docs.dify.ai"
            target="_blank"
            rel="noreferrer"
            aria-label="Dify documentation"
            className={iconButtonVariants({ size: 'lg', variant: 'secondary' })}
          >
            <span aria-hidden="true" className="i-ri-book-open-line size-4" />
          </a>
        }
      />
      <TooltipContent>Dify documentation</TooltipContent>
    </Tooltip>
  )
}
