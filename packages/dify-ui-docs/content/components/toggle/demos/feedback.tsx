import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Toggle } from '@langgenius/dify-ui/toggle'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@langgenius/dify-ui/tooltip'
import * as React from 'react'

type Rating = 'like' | 'dislike' | null

export function ToggleFeedbackDemo() {
  const [rating, setRating] = React.useState<Rating>(null)

  return (
    <div className="flex w-full max-w-80 flex-col gap-2">
      <p className="rounded-2xl bg-background-section-burn px-4 py-3 body-md-regular text-text-primary">
        Your workspace keeps workflow run logs for 30 days. Export them from the Logs page to keep
        them longer.
      </p>
      <TooltipProvider>
        <div role="group" aria-label="Rate this answer" className="flex items-center gap-0.5">
          <Tooltip>
            <TooltipTrigger
              render={
                <Toggle
                  pressed={rating === 'like'}
                  onPressedChange={(pressed) => setRating(pressed ? 'like' : null)}
                  className="data-pressed:bg-state-accent-active data-pressed:text-text-accent data-pressed:hover:bg-state-accent-active-alt"
                  render={
                    <IconButton aria-label="Good answer">
                      <span
                        aria-hidden="true"
                        className={
                          rating === 'like'
                            ? 'i-ri-thumb-up-fill size-4'
                            : 'i-ri-thumb-up-line size-4'
                        }
                      />
                    </IconButton>
                  }
                />
              }
            />
            <TooltipContent side="bottom">Good answer</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger
              render={
                <Toggle
                  pressed={rating === 'dislike'}
                  onPressedChange={(pressed) => setRating(pressed ? 'dislike' : null)}
                  className="data-pressed:bg-state-destructive-hover data-pressed:text-text-destructive data-pressed:hover:bg-state-destructive-hover-alt data-pressed:hover:text-text-destructive"
                  render={
                    <IconButton aria-label="Bad answer">
                      <span
                        aria-hidden="true"
                        className={
                          rating === 'dislike'
                            ? 'i-ri-thumb-down-fill size-4'
                            : 'i-ri-thumb-down-line size-4'
                        }
                      />
                    </IconButton>
                  }
                />
              }
            />
            <TooltipContent side="bottom">Bad answer</TooltipContent>
          </Tooltip>
        </div>
      </TooltipProvider>
    </div>
  )
}
