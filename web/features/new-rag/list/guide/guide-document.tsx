import type { Recording } from './captures'
import { cn } from '@langgenius/dify-ui/cn'
import { useRef } from 'react'
import { useSceneBeat } from '@/app/components/base/quick-guide/scene-context'
import { easeInOut } from '@/app/components/base/timeline/path'
import { useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { Anchor, Highlight } from './anchor'
import { beats, progress } from './script'

/** The two thumbnails open the document viewer, which occupies the whole stage. */
function Illustration({ recording, name }: { recording: Recording; name: 'flow' | 'filters' }) {
  const ref = useRef<HTMLDivElement>(null)
  const start = beats[name]
  const close = name === 'flow' ? 'closeFlow' : 'closeFilters'
  const end = beats[close]
  useTimelineWrite(({ seconds }) => {
    if (!ref.current) return
    const enter = progress(seconds - start, 0.36)
    const leave = progress(seconds - end, 0.22)
    ref.current.style.opacity = String(enter - leave)
  })
  return (
    <div ref={ref} className="absolute inset-0 opacity-0">
      <img alt="" src={recording.image(name)} className="size-full" />
      {name === 'filters' && (
        <Highlight start={start + 0.72} end={end - 0.16} x={527} y={324} width={285} height={65} />
      )}
      <Anchor name={close} x={822} y={28} click={end} />
    </div>
  )
}

/** Keep the same article and scroll position when Research reopens its cited chunk. */
export function GuideDocument({ recording }: { recording: Recording }) {
  const beat = useSceneBeat()
  const { scrollDistance, flowScroll, countY, thumbnailY, passageY, image } = recording
  const pageRef = useRef<HTMLDivElement>(null)
  const articleRef = useRef<HTMLImageElement>(null)
  const highlightRef = useRef<HTMLDivElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (!pageRef.current || !articleRef.current || !highlightRef.current) return
    const first = easeInOut(progress(seconds - beats.detail - 0.94, 0.93))
    const selected = easeInOut(progress(seconds - beats.section, 0.8))
    const offset = flowScroll * first + (scrollDistance - flowScroll) * selected
    articleRef.current.style.translate = `0 ${-offset}px`
    const reveal = seconds < beats.open ? 1 : easeInOut(progress(seconds - beats.open - 0.1, 0.4))
    pageRef.current.style.clipPath = `inset(0 0 0 ${(1 - reveal) * 100}%)`
    highlightRef.current.style.scale = `${easeInOut(progress(seconds - beats.open - 2.05, 0.68))} 1`
  })
  const hidden = beat < beats.detail || (beat >= beats.ask && beat < beats.open)
  return (
    <div ref={pageRef} className={cn('absolute inset-0 bg-white', hidden && 'invisible')}>
      <img alt="" src={image('segments')} className="size-full" />
      <img
        alt=""
        src={image('selection')}
        className={cn(
          'absolute inset-s-[180px] top-[74px] h-[80px] w-[144px]',
          beat < beats.section && 'invisible',
        )}
      />
      <div className="absolute inset-s-[336px] top-[74px] h-[404px] w-[270px] overflow-hidden bg-white">
        <img
          alt=""
          ref={articleRef}
          src={image('contents')}
          className="w-full"
          style={{ height: scrollDistance + 404 }}
        />
      </div>
      <Highlight
        start={beats.section + 1.3}
        end={beats.filters - 0.14}
        x={347}
        y={108}
        width={249}
        height={recording.language === 'en' ? 73 : 62}
      />
      <Highlight
        start={beats.closeFilters + 1.2}
        end={beats.ask - 1.6}
        x={631}
        y={countY - 9}
        width={112}
        height={19}
      />
      <div
        ref={highlightRef}
        className="absolute inset-s-[345px] h-[46px] w-[253px] origin-left rounded-sm bg-state-accent-solid/10"
        style={{ top: passageY - 1 }}
      />
      <Anchor name="outline" x={390} y={209} />
      <Anchor name="flow" x={359} y={219} click={beats.flow} />
      <Anchor
        name="section"
        x={300}
        y={recording.language === 'en' ? 139 : 119}
        click={beats.section}
      />
      <Anchor name="summary" x={383} y={119} />
      <Anchor name="filters" x={359} y={thumbnailY} click={beats.filters} />
      <Anchor name="count" x={704} y={countY} />
      <Anchor name="document" x={410} y={221} />
      <Anchor name="passage" x={342} y={passageY + 7} />
      <Illustration recording={recording} name="flow" />
      <Illustration recording={recording} name="filters" />
      <Anchor name="segment" x={519} y={356} />
    </div>
  )
}
