import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'

const nodes = [
  'Start',
  'Question classifier',
  'Knowledge retrieval',
  'LLM',
  'Code',
  'HTTP request',
  'Template',
  'Answer',
]

export function ScrollAreaHorizontalDemo() {
  return (
    <ScrollArea className="w-full max-w-md rounded-xl">
      <ScrollAreaViewport
        role="region"
        aria-label="Workflow nodes"
        className="border-[0.5px] border-components-panel-border bg-components-panel-bg"
      >
        <ScrollAreaContent>
          <ol className="flex gap-2 p-3 pb-5">
            {nodes.map((node, index) => (
              <li
                key={node}
                className="flex shrink-0 items-center gap-2 rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-3 py-2 system-sm-medium whitespace-nowrap text-text-secondary"
              >
                <span className="system-xs-regular text-text-tertiary">{index + 1}</span>
                {node}
              </li>
            ))}
          </ol>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar orientation="horizontal">
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}
