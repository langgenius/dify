import type { Recording } from './captures'
import { cn } from '@langgenius/dify-ui/cn'
import { useRef } from 'react'
import { useSceneBeat } from '@/app/components/base/quick-guide/scene-context'
import { easeInOut } from '@/app/components/base/timeline/path'
import { useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { Anchor, Highlight } from './anchor'
import { beats, progress } from './script'

/** Keep the real form in place while the camera moves down to the file picker. */
function CreationForm({ recording }: { recording: Recording }) {
  const beat = useSceneBeat()
  const nameRef = useRef<HTMLSpanElement>(null)
  const descriptionRef = useRef<HTMLSpanElement>(null)
  const filesRef = useRef<HTMLImageElement>(null)
  useTimelineWrite(({ seconds, playing }) => {
    if (!nameRef.current || !descriptionRef.current || !filesRef.current) return
    const initial = !playing && seconds === 0
    nameRef.current.style.scale = initial ? '0' : `${1 - progress(seconds - 0.38, 0.52)} 1`
    descriptionRef.current.style.scale = initial ? '0' : `${1 - progress(seconds - 1.03, 0.68)} 1`
    filesRef.current.style.clipPath = `inset(0 0 ${(1 - easeInOut(progress(seconds - beats.files, 0.38))) * 100}% 0)`
  })
  return (
    <div
      className={cn(
        'absolute inset-s-[299px] top-[5px] w-[628px] origin-top-left scale-40',
        beat >= beats.list && 'invisible',
      )}
    >
      <img alt="" src={recording.image('create')} fetchPriority="high" className="w-full" />
      <span
        ref={nameRef}
        className="absolute inset-s-[50px] top-[96px] h-[21px] origin-right bg-[#f2f3f7]"
        style={{ width: recording.nameWidth }}
      />
      <span
        ref={descriptionRef}
        className="absolute inset-s-[50px] top-[176px] h-[37px] origin-right bg-[#f2f3f7]"
        style={{ width: recording.descriptionWidth }}
      />
      <img
        alt=""
        src={recording.image('choose')}
        className={cn('absolute inset-s-0 top-[380px] w-full', beat < beats.mode && 'invisible')}
      />
      <img
        alt=""
        ref={filesRef}
        src={recording.image('upload')}
        className="absolute inset-s-0 top-[560px] w-full"
      />
      <Anchor name="form" x={314} y={190} />
      <Anchor name="name" x={52} y={108} click={0.35} />
      <Anchor name="description" x={52} y={189} click={1.02} />
      <Anchor name="permission" x={100} y={recording.permissionY} />
      <Anchor name="mode" x={65} y={recording.uploadY} click={beats.mode} />
      <Anchor name="drop" x={314} y={recording.dropY} click={beats.pick} />
      <Anchor name="files" x={64} y={recording.dropY + 144} />
      <Anchor name="submit" x={recording.submitX} y={1141} click={beats.submit} />
    </div>
  )
}

/** Upload lands on Documents. Visit Overview, then return via the same sidebar. */
function Workspace({ recording }: { recording: Recording }) {
  const beat = useSceneBeat()
  const dashboardRef = useRef<HTMLImageElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (dashboardRef.current) {
      const scroll = easeInOut(progress(seconds - beats.overview - 4.16, 0.68))
      dashboardRef.current.style.translate = `0 ${-82 * scroll}px`
    }
  })
  return (
    <div
      className={cn('absolute inset-0', (beat < beats.list || beat >= beats.detail) && 'invisible')}
    >
      <img alt="" src={recording.image('documents')} className="size-full" />
      <div
        className={cn('absolute inset-0 overflow-hidden', beat !== beats.overview && 'invisible')}
      >
        {/* Scroll the metrics and activity together, leaving the workspace navigation fixed. */}
        <img alt="" src={recording.image('overview')} className="w-full" />
        <div className="absolute inset-y-0 inset-s-[167px] w-[683px] overflow-hidden">
          <img
            alt=""
            ref={dashboardRef}
            src={recording.image('overview')}
            className="absolute -inset-s-[167px] top-0 w-[850px] max-w-none"
          />
        </div>
        <Highlight
          start={beats.overview + 1.26}
          end={beats.overview + 2.5}
          x={183}
          y={38}
          width={255}
          height={62}
        />
      </div>
      <Highlight
        start={beats.documents + 0.67}
        end={beats.detail - 0.05}
        x={204}
        y={recording.rowY - 15}
        width={398}
        height={31}
      />
      <Anchor name="workspace" x={425} y={239} />
      <Anchor name="overview" x={56} y={93} click={beats.overview} />
      <Anchor name="total" x={362} y={89} />
      <Anchor name="chart" x={738} y={222} />
      <Anchor name="activity" x={404} y={365} />
      <Anchor name="navigation" x={112} y={205} />
      <Anchor name="documents" x={57} y={138} click={beats.documents} />
      <Anchor name="ready" x={580} y={recording.rowY} />
      <Anchor name="file" x={278} y={recording.rowY} click={beats.detail} />
    </div>
  )
}

export function Setup({ recording }: { recording: Recording }) {
  const beat = useSceneBeat()
  return (
    <div className={cn('absolute inset-0 bg-white', beat >= beats.detail && 'invisible')}>
      <CreationForm recording={recording} />
      <Workspace recording={recording} />
    </div>
  )
}
