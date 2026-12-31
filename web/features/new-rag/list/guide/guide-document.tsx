import type { Recording } from './captures'
import { cn } from '@langgenius/dify-ui/cn'
import { useRef } from 'react'
import { useSceneBeat } from '@/app/components/base/quick-guide/scene-context'
import { easeInOut } from '@/app/components/base/timeline/path'
import { useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { Anchor, Highlight } from './anchor'
import { organize, progress, research } from './script'

/** The outline selection and the research citation lead to the same section. */
export function GuideDocument({
  recording,
  fromCitation = false,
}: {
  recording: Recording
  fromCitation?: boolean
}) {
  const beat = useSceneBeat()
  const { scrollDistance, countY, passageY, image } = recording
  const pageRef = useRef<HTMLDivElement>(null)
  const articleRef = useRef<HTMLImageElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (!pageRef.current || !articleRef.current) return
    const selected = fromCitation ? 1 : easeInOut(progress(seconds - organize.section, 0.76))
    articleRef.current.style.translate = `0 ${-scrollDistance * selected}px`
    if (fromCitation)
      pageRef.current.style.opacity = String(progress(seconds - research.open, 0.28))
  })

  return (
    <div ref={pageRef} className={cn('absolute inset-0 bg-white', fromCitation && 'opacity-0')}>
      <img alt="" src={image('segments')} className="size-full" />
      <img
        alt=""
        src={image('selection')}
        className={cn(
          'absolute inset-s-[180px] top-[74px] h-[80px] w-[144px]',
          !fromCitation && beat < organize.section && 'invisible',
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
      <Anchor name="passage" x={335} y={passageY + 7} />
      {fromCitation ? (
        <Highlight start={research.open + 0.35} x={345} y={passageY - 1} width={253} height={46} />
      ) : (
        <>
          <Highlight start={0.2} end={1.3} x={631} y={countY - 9} width={112} height={19} />
          <Highlight
            start={organize.section + 0.85}
            x={347}
            y={108}
            width={249}
            height={recording.language === 'en' ? 73 : 62}
          />
          <Anchor name="count" x={704} y={countY} />
          <Anchor
            name="section"
            x={267}
            y={recording.language === 'en' ? 139 : 119}
            click={organize.section}
          />
          <Anchor name="summary" x={383} y={119} />
        </>
      )}
    </div>
  )
}
