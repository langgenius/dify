import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbSeparator,
} from '@langgenius/dify-ui/breadcrumb'

export function BreadcrumbCurrentLinkDemo() {
  return (
    <Breadcrumb aria-label="App section path">
      <BreadcrumbList>
        <BreadcrumbItem>
          <BreadcrumbLink
            href="https://example.com/studio"
            onClick={(event) => event.preventDefault()}
          >
            Studio
          </BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbLink
            href="https://example.com/studio/support-bot"
            onClick={(event) => event.preventDefault()}
          >
            Customer support bot
          </BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbLink
            href="https://example.com/studio/support-bot/logs"
            aria-current="page"
            onClick={(event) => event.preventDefault()}
          >
            Logs
          </BreadcrumbLink>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}
