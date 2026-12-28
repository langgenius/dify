import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@langgenius/dify-ui/breadcrumb'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

const fullLabel = 'Research and development documentation'

export function BreadcrumbTruncatedLabelDemo() {
  return (
    <Breadcrumb aria-label="Knowledge base path">
      <BreadcrumbList>
        <BreadcrumbItem>
          <BreadcrumbLink
            href="https://example.com/knowledge"
            onClick={(event) => event.preventDefault()}
          >
            Knowledge
          </BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem className="max-w-32">
          <Tooltip>
            <TooltipTrigger
              render={
                <BreadcrumbLink
                  href="https://example.com/knowledge/research-and-development"
                  onClick={(event) => event.preventDefault()}
                />
              }
            >
              <span className="truncate">{fullLabel}</span>
            </TooltipTrigger>
            <TooltipContent>{fullLabel}</TooltipContent>
          </Tooltip>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbPage>Overview</BreadcrumbPage>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}
