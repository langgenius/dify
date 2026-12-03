import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

export function CollapsibleHiddenUntilFoundDemo() {
  return (
    <Collapsible className="w-80 rounded-lg border border-components-panel-border bg-components-panel-bg p-1">
      <CollapsibleTrigger className="group flex min-h-8 w-full items-center justify-between gap-2 rounded-lg px-2.5 text-start system-sm-medium text-text-secondary hover:bg-state-base-hover hover:text-text-primary data-panel-open:text-text-primary">
        Supported file types
        <span
          aria-hidden="true"
          className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-100 ease-out group-data-panel-open:rotate-90 motion-reduce:transition-none [&:dir(rtl)]:-scale-x-100 [&:dir(rtl)]:group-data-panel-open:-rotate-90"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel hiddenUntilFound>
        <p className="px-2.5 pt-1 pb-2 system-sm-regular text-text-secondary">
          TXT, Markdown, PDF, HTML, XLSX, DOCX and CSV, up to 15 MB each.
        </p>
      </CollapsiblePanel>
    </Collapsible>
  )
}
