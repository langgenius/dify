import type { Recording } from './captures'
import { cn } from '@langgenius/dify-ui/cn'
import { useRef } from 'react'
import { useSceneBeat } from '@/app/components/base/quick-guide/scene-context'
import { easeInOut } from '@/app/components/base/timeline/path'
import { useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { Anchor, Highlight } from './anchor'
import { add, progress } from './script'

/** Fit the tall Cloud capture into a laptop viewport. Only the form scrolls. */
export function Setup({ recording }: { recording: Recording }) {
  const beat = useSceneBeat()
  const formRef = useRef<HTMLDivElement>(null)
  const filesRef = useRef<HTMLImageElement>(null)
  const { image, uploadRow, dropY, submitX } = recording
  // Keep the options heading, then the selected row, just below the fixed form header.
  const optionsScroll = 320
  const uploadScroll = optionsScroll + (recording.language === 'ja' ? 16 : 0)
  const submitScroll = optionsScroll + uploadRow.top
  useTimelineWrite(({ seconds }) => {
    if (!formRef.current || !filesRef.current) return
    const toUpload = easeInOut(progress(seconds - 0.56, 0.92))
    const toSubmit = easeInOut(progress(seconds - 4.16, 0.84))
    formRef.current.style.translate = `0 ${-uploadScroll * toUpload - (submitScroll - uploadScroll) * toSubmit}px`
    const files = easeInOut(progress(seconds - add.files, 0.35))
    filesRef.current.style.clipPath = `inset(0 0 ${(1 - files) * 100}% 0)`
  })

  return (
    <div dir="ltr" className="absolute inset-0 overflow-hidden">
      <img alt="" src={image('form')} className="absolute top-0 w-full" />
      <div className="absolute end-0 top-[72px] bottom-4 w-1/2 overflow-hidden">
        <img
          alt=""
          src={image('form')}
          className="absolute end-0 -top-[304px] w-[200%] max-w-none"
        />
      </div>
      <div className="absolute inset-s-[12px] top-[86px] bottom-4 w-[628px] overflow-hidden">
        <div ref={formRef} className="absolute -top-[70px] w-full">
          <img
            alt=""
            src={image('form')}
            className="absolute -inset-s-[12px] -top-4 w-[1280px] max-w-none"
          />
          {/* Both captures share the options origin in the full form, including after selection. */}
          <div className="absolute top-[399px] w-full">
            <img
              alt=""
              src={image('choose')}
              className={cn('w-full', beat < add.mode && 'invisible')}
            />
            <img
              alt=""
              ref={filesRef}
              src={image('upload')}
              className="absolute top-[180px] w-full"
            />
            <Highlight
              start={1.3}
              end={add.mode}
              x={42}
              y={uploadRow.top + 1}
              width={544}
              height={uploadRow.height - 2}
              radius={11}
            />
            <Anchor name="mode" x={66} y={uploadRow.top + uploadRow.height / 2} click={add.mode} />
            <Anchor name="drop" x={314} y={dropY} click={add.pick} />
            <Anchor name="files" x={64} y={dropY + 144} />
            <Anchor name="submit" x={submitX} y={761} click={add.submit} />
          </div>
        </div>
      </div>
      <img
        alt=""
        src={image('form')}
        className="absolute bottom-0 w-full [clip-path:inset(1264px_0_0_0)]"
      />
    </div>
  )
}
