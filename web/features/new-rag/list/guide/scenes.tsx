import type { Recording } from './captures'
import type { Target } from './script'
import type { GuideSceneProps } from '@/app/components/base/quick-guide/scene-frame'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { sceneStage } from '@/app/components/base/quick-guide/scene-context'
import { GuideSceneFrame } from '@/app/components/base/quick-guide/scene-frame'
import { easeInOut } from '@/app/components/base/timeline/path'
import { useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { Anchor, Highlight } from './anchor'
import { useGuideRecording } from './captures'
import { GuideDocument } from './guide-document'
import { progress, research, scripts } from './script'
import { Setup } from './setup'

const resultsHeight = 297

/** Keep the test input and the Cloud result header in view as the answer scrolls. */
function Results({ recording }: { recording: Recording }) {
  const { image, marker, open, citationScroll, analysisY } = recording
  const researchWidth = recording.language === 'zh' ? 40 : 52
  const paneRef = useRef<HTMLDivElement>(null)
  const resultsRef = useRef<HTMLDivElement>(null)
  const answerRef = useRef<HTMLImageElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (!paneRef.current || !resultsRef.current || !answerRef.current) return
    paneRef.current.style.opacity = String(progress(seconds - research.run, 0.18))
    const collapse = easeInOut(progress(seconds - research.collapse, 0.32))
    answerRef.current.style.clipPath = `inset(0 0 ${(1 - collapse) * 100}% 0)`
    const toCitation = easeInOut(progress(seconds - research.cite, 0.5))
    const toButton = easeInOut(progress(seconds - research.cite - 0.55, 0.55))
    resultsRef.current.style.translate = `0 ${-resultsHeight * toCitation - citationScroll * toButton}px`
  })

  return (
    <>
      <img alt="" src={image('research')} className="size-full" />
      <div ref={paneRef} className="absolute inset-0 opacity-0">
        <img alt="" src={image('log')} className="size-full" />
        <div
          className="absolute inset-s-[494px] top-[85px] w-[338px] overflow-hidden"
          style={{ height: resultsHeight }}
        >
          <div ref={resultsRef}>
            <img
              ref={answerRef}
              alt=""
              src={image('answer')}
              className="w-full"
              style={{ height: resultsHeight }}
            />
            <img
              alt=""
              src={image('citation')}
              className="w-full"
              style={{ height: resultsHeight + citationScroll }}
            />
          </div>
        </div>
      </div>
      <Highlight
        start={0.05}
        end={research.run}
        x={recording.researchX - researchWidth / 2}
        y={154}
        width={researchWidth}
        height={19}
      />
      <Highlight
        start={research.run + 0.32}
        end={research.collapse}
        x={511}
        y={115}
        width={303}
        height={analysisY - 71}
      />
      <Highlight
        start={research.collapse + 0.48}
        end={research.cite + 0.12}
        x={marker[0] - 9}
        y={marker[1] - 8}
        width={18}
        height={16}
      />
      <Anchor name="research" x={recording.researchX} y={164} />
      <Anchor name="run" x={recording.runX} y={164} click={research.run} />
      <Anchor name="plan" x={523} y={126} />
      <Anchor name="analysis" x={523} y={analysisY} />
      <Anchor name="collapse" x={recording.collapseX} y={99} click={research.collapse} />
      <Anchor name="marker" x={marker[0]} y={marker[1]} click={research.cite} />
      <Anchor name="open" x={open[0]} y={open[1]} click={research.open} />
    </>
  )
}

export default function KnowledgeScene({
  step,
  ...props
}: GuideSceneProps & { step: keyof typeof scripts }) {
  const { t } = useTranslation(['knowledgeSpace'])
  const recording = useGuideRecording()
  const isResearch = step === 'research'
  return (
    <>
      {isResearch && <p className="sr-only">{t(($) => $['guide.question'])}</p>}
      <GuideSceneFrame<string, Target> script={scripts[step]} {...props}>
        {step === 'add' ? (
          <Setup recording={recording} />
        ) : (
          <div
            dir="ltr"
            className="absolute inset-s-0 top-0 w-[850px] origin-top-left bg-white"
            style={{
              height: (sceneStage.height * 850) / sceneStage.width,
              scale: sceneStage.width / 850,
            }}
          >
            <Anchor name="workspace" x={166} y={0} />
            {isResearch && <Results recording={recording} />}
            <GuideDocument recording={recording} fromCitation={isResearch} />
          </div>
        )}
      </GuideSceneFrame>
    </>
  )
}
