import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import * as React from 'react'

const activity = [
  { time: '10:42', note: 'Maya published version 14 of Customer support bot.' },
  { time: '10:15', note: 'Leo added 3 documents to the Product FAQ knowledge base.' },
  { time: '09:58', note: 'The nightly sync workflow finished without errors.' },
  { time: '09:31', note: 'Ana changed the default model for all new apps.' },
  { time: '09:07', note: 'Maya invited sam@example.com as an editor.' },
  { time: '08:44', note: 'The HTTP request node in Order lookup retried twice.' },
  { time: '08:20', note: 'Leo enabled annotation replies for Customer support bot.' },
]

export function ScrollAreaHeroDemo() {
  const titleId = React.useId()

  return (
    <div className="flex w-full max-w-80 flex-col gap-2">
      <p id={titleId} className="system-sm-semibold text-text-primary">
        Recent activity
      </p>
      <ScrollArea className="h-56 rounded-xl">
        <ScrollAreaViewport
          role="region"
          aria-labelledby={titleId}
          className="border-[0.5px] border-components-panel-border bg-components-panel-bg"
        >
          <ScrollAreaContent style={{ minWidth: 0 }}>
            <ul className="flex flex-col py-1.5 ps-3 pe-4">
              {activity.map((entry) => (
                <li key={entry.time} className="flex gap-3 py-1.5">
                  <span className="shrink-0 pt-px system-xs-regular text-text-tertiary tabular-nums">
                    {entry.time}
                  </span>
                  <span className="system-sm-regular text-pretty text-text-secondary">
                    {entry.note}
                  </span>
                </li>
              ))}
            </ul>
          </ScrollAreaContent>
        </ScrollAreaViewport>
        <ScrollAreaScrollbar>
          <ScrollAreaThumb />
        </ScrollAreaScrollbar>
      </ScrollArea>
    </div>
  )
}
