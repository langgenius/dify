import type { Recording } from './captures'
import type { GuidePlayback } from '@/app/components/base/quick-guide/scene-context'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { use, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { sceneStage, useSceneBeat } from '@/app/components/base/quick-guide/scene-context'
import { GuideSceneFrame } from '@/app/components/base/quick-guide/scene-frame'
import { easeInOut } from '@/app/components/base/timeline/path'
import {
  TimelineContext,
  useTimeline,
  useTimelineWrite,
} from '@/app/components/base/timeline/use-timeline'
import { Anchor, Highlight } from './anchor'
import { useGuideRecording } from './captures'
import { GuideDocument } from './guide-document'
import { beats, chapters, createScript, progress } from './script'
import { Setup } from './setup'

/** Uncover the actual text in the input, one line at a time, without re-typesetting it. */
function Query({ recording }: { recording: Recording }) {
  const beat = useSceneBeat()
  const maskRef = useRef<HTMLDivElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (!maskRef.current) return
    const total = recording.lines.reduce((sum, width) => sum + width, 0)
    let visible = total * progress(seconds - beats.ask - 0.75, 2.05)
    for (const line of maskRef.current.children) {
      const row = line as HTMLElement
      const width = Number(row.dataset.width)
      row.style.width = visible >= width ? '0' : `${280 - Math.max(0, visible)}px`
      visible -= width
    }
  })

  return (
    <>
      <img
        src={recording.image('quick')}
        alt=""
        className={cn(
          'absolute inset-s-0 top-0 w-[494px]',
          beat >= beats.research && '[clip-path:inset(0_0_112px_0)]',
        )}
      />
      <div
        ref={maskRef}
        className="absolute inset-s-[190px] top-[60px] flex w-[280px] flex-col items-end"
      >
        {recording.lines.map((width) => (
          <div key={width} data-width={width} className="h-[13.4px] bg-white" />
        ))}
      </div>
      <img
        src={recording.image('research')}
        alt=""
        className={cn(
          'absolute inset-s-[170px] top-[144px] w-[318px]',
          beat < beats.research && 'invisible',
        )}
      />
      <Anchor name="menu" x={65} y={161} click={beats.ask} />
      <Anchor name="question" x={331} y={129} />
      <Anchor name="input" x={294} y={119} />
      <Anchor name="research" x={recording.researchX} y={164} click={beats.research} />
      <Anchor name="run" x={recording.runX} y={164} click={beats.run} />
    </>
  )
}

const resultsHeight = 297

/** Only the scrolling viewport moves. The Cloud result header stays in place. */
function Results({ recording }: { recording: Recording }) {
  const { image, marker, open, chunkY, citationScroll, sourcesY, analysisY } = recording
  const paneRef = useRef<HTMLDivElement>(null)
  const resultsRef = useRef<HTMLDivElement>(null)
  const answerRef = useRef<HTMLImageElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (!paneRef.current || !resultsRef.current || !answerRef.current) return
    paneRef.current.style.opacity = String(progress(seconds - beats.run, 0.18))
    const collapse = easeInOut(progress(seconds - beats.collapse, 0.42))
    answerRef.current.style.clipPath = `inset(0 0 ${(1 - collapse) * 100}% 0)`
    const toCitation = easeInOut(progress(seconds - beats.cite, 0.65))
    const toButton = easeInOut(progress(seconds - beats.cite - 1.38, 1.07))
    resultsRef.current.style.translate = `0 ${-resultsHeight * toCitation - citationScroll * toButton}px`
  })

  return (
    <>
      <div ref={paneRef} className="absolute inset-s-[488px] top-[42px] h-[374px] w-[356px]">
        <img alt="" src={image('log')} className="size-full" />
        <div
          className="absolute inset-s-[6px] top-[43px] w-[338px] overflow-hidden"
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
        start={beats.run + 1.12}
        end={beats.sources - 0.22}
        x={511}
        y={115}
        width={303}
        height={sourcesY - 126}
      />
      <Highlight
        start={beats.sources + 0.46}
        end={beats.analysis - 0.1}
        x={511}
        y={sourcesY - 10}
        width={303}
        height={analysisY - sourcesY}
      />
      <Highlight
        start={beats.analysis + 0.5}
        end={beats.collapse - 1.45}
        x={511}
        y={analysisY - 9}
        width={303}
        height={49}
      />
      <Anchor name="plan" x={523} y={126} />
      <Anchor name="sources" x={523} y={sourcesY} />
      <Anchor name="analysis" x={523} y={analysisY} />
      <Anchor name="collapse" x={recording.collapseX} y={99} click={beats.collapse} />
      <Anchor name="answer" x={663} y={recording.answerY} />
      <Anchor name="marker" x={marker[0]} y={marker[1]} click={beats.cite} />
      <Anchor name="chunk" x={519} y={chunkY + 9} />
      <Anchor name="open" x={open[0]} y={open[1]} click={beats.open} />
    </>
  )
}

const chapterIcons = [
  'i-ri-add-circle-line',
  'i-ri-upload-cloud-2-line',
  'i-ri-dashboard-line',
  'i-ri-file-list-3-line',
  'i-ri-question-answer-line',
  'i-ri-search-line',
  'i-ri-chat-3-line',
  'i-ri-book-open-line',
]

function Navigation({ recording, onPause }: { recording: Recording; onPause: () => void }) {
  const { citation, language } = recording
  const { t } = useTranslation(['knowledgeSpace'])
  const timeline = use(TimelineContext)
  const current = useTimeline(({ seconds }) =>
    chapters.reduce((active, { start }, index) => (seconds >= start ? index : active), 0),
  )
  const tracksRef = useRef<HTMLDivElement>(null)
  const labels = [
    t(($) => $['guide.create']),
    t(($) => $['guide.upload']),
    t(($) => $['guide.overview']),
    t(($) => $['guide.segments']),
    t(($) => $['guide.ask']),
    t(($) => $['guide.analyze']),
    t(($) => $['guide.answer']),
    t(($) => $['guide.source']),
  ]
  const hints = [
    t(($) => $['guide.createHint']),
    t(($) => $['guide.uploadHint']),
    t(($) => $['guide.overviewHint']),
    t(($) => $['guide.segmentsHint']),
    t(($) => $['guide.askHint']),
    t(($) => $['guide.analyzeHint']),
    t(($) => $['guide.answerHint']),
    t(($) => $['guide.sourceHint'], { citation }),
  ]
  useTimelineWrite(({ seconds, duration }) => {
    chapters.forEach(({ start }, i) => {
      const track = tracksRef.current?.children[i]
      const end = chapters[i + 1]?.start ?? duration
      if (track instanceof HTMLElement)
        track.style.setProperty('--progress', String(progress(seconds - start, end - start)))
    })
  })

  return (
    <div className="min-w-0 flex-1 pe-2">
      <div className="grid min-h-9 items-center body-md-medium text-text-secondary">
        {hints.map((hint, i) => (
          <p
            key={chapters[i]?.start}
            className={cn('col-start-1 row-start-1 text-pretty', current !== i && 'invisible')}
            aria-hidden={current !== i}
          >
            {hint}
          </p>
        ))}
      </div>
      <div
        ref={tracksRef}
        className={cn(
          '-ms-9 mt-1 grid grid-cols-8 gap-1 @lg:gap-1.5',
          'opacity-0 transition-opacity group-hover/guide:opacity-100 group-has-focus-visible/guide:opacity-100 motion-reduce:transition-none [@media(hover:none)]:opacity-100',
          language === 'ja' && '@[596px]:grid-cols-[1fr_1.35fr_repeat(6,1fr)]',
        )}
      >
        {chapters.map(({ start, inspect }, i) => (
          <Button
            key={start}
            variant="ghost"
            size="sm"
            aria-pressed={i === current}
            className={cn(
              'h-auto min-w-0 flex-col justify-start gap-1.5 px-0 py-1 text-center wrap-anywhere whitespace-normal',
              i === current ? 'text-text-accent' : 'text-text-tertiary',
            )}
            onClick={() => {
              timeline?.pause()
              timeline?.seek(inspect)
              onPause()
            }}
          >
            <span
              aria-hidden
              className="h-0.75 w-full overflow-hidden rounded-full bg-divider-regular"
            >
              <span
                className="block size-full origin-left rounded-full bg-state-accent-solid rtl:origin-right"
                style={{ scale: 'var(--progress) 1' }}
              />
            </span>
            <span className={cn(language !== 'zh' && '@max-[596px]:sr-only')}>{labels[i]}</span>
            {language !== 'zh' && (
              <span aria-hidden className={cn('size-4 @[596px]:hidden', chapterIcons[i])} />
            )}
          </Button>
        ))}
      </div>
      <p className="sr-only">
        {t(($) => $['guide.question'])} {t(($) => $['guide.sources.summary'])}
      </p>
    </div>
  )
}

export default function KnowledgeDemo({ suspended }: { suspended: boolean }) {
  const { t } = useTranslation(['common'])
  const recording = useGuideRecording()
  const [playback, setPlayback] = useState<GuidePlayback>('auto')
  return (
    <GuideSceneFrame
      key={recording.locale}
      playback={suspended ? 'paused' : playback}
      onPlaybackChange={setPlayback}
      playLabel={t(($) => $['operation.play'])}
      pauseLabel={t(($) => $['operation.pause'])}
      script={createScript(recording)}
      controls={<Navigation recording={recording} onPause={() => setPlayback('paused')} />}
    >
      <div
        dir="ltr"
        className="absolute inset-s-0 top-0 w-[850px] origin-top-left bg-white"
        style={{
          height: (sceneStage.height * 850) / sceneStage.width,
          scale: sceneStage.width / 850,
        }}
      >
        <Query recording={recording} />
        <Results recording={recording} />
        <Setup recording={recording} />
        <GuideDocument recording={recording} />
      </div>
    </GuideSceneFrame>
  )
}
