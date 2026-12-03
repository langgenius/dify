import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'

const paragraphs = [
  'You are a support assistant for a cloud storage product. Answer in the language the user writes in.',
  'Use the retrieved knowledge as the only source of facts. When the context does not cover the question, say so and suggest contacting support.',
  'Keep answers under 120 words. Use a numbered list for steps and inline code for settings, paths and commands.',
  'Never ask for passwords, recovery codes or payment details. If the user shares one, tell them to rotate it.',
  'When the user reports data loss, collect the account email, the affected folder and the time it was last seen before suggesting a restore.',
]

export function ScrollAreaScrollFadeDemo() {
  return (
    <ScrollArea className="h-48 w-80 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg">
      <ScrollAreaViewport
        role="region"
        aria-label="System prompt"
        className="mask-linear-[to_bottom,transparent_0,black_min(40px,var(--scroll-area-overflow-y-start,0px)),black_calc(100%-min(40px,var(--scroll-area-overflow-y-end,40px))),transparent_100%] mask-no-repeat"
      >
        <ScrollAreaContent style={{ minWidth: 0 }}>
          <div className="flex flex-col gap-3 py-3 ps-4 pe-6 system-sm-regular text-text-secondary">
            {paragraphs.map((paragraph) => (
              <p key={paragraph}>{paragraph}</p>
            ))}
          </div>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar className="opacity-0 data-hovering:opacity-100 data-scrolling:opacity-100 data-scrolling:duration-0">
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}
