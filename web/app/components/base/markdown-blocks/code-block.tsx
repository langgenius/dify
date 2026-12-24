import type { EChartsOption, EChartsType } from 'echarts'
import type EChartsReact from 'echarts-for-react'
import type { EChartsReactProps } from 'echarts-for-react'
import type { ReactElement } from 'react'
import type { CodeTheme } from './code-highlight'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Toggle } from '@langgenius/dify-ui/toggle'
import {
  lazy,
  memo,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import CopyIcon from '@/app/components/base/copy-icon'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import ErrorBoundary from '@/app/components/base/markdown/error-boundary'
import { useResolvedTheme } from '@/features/theme/hooks'
import { highlightCode } from './code-highlight'

const MermaidDiagram = lazy(() =>
  import('./mermaid-diagram').then((module) => ({ default: module.MermaidDiagram })),
)
// React.lazy preserves the chart adapter's ref and loads each runtime only when rendered.
const ReactEcharts = lazy(() => import('echarts-for-react'))
const MarkdownMusic = lazy(() => import('./music'))
const SVGRenderer = lazy(() => import('@/app/components/base/svg-gallery'))

const capitalizationLanguageNameMap: Record<string, string> = {
  sql: 'SQL',
  javascript: 'JavaScript',
  java: 'Java',
  typescript: 'TypeScript',
  vbscript: 'VBScript',
  css: 'CSS',
  html: 'HTML',
  xml: 'XML',
  php: 'PHP',
  python: 'Python',
  yaml: 'Yaml',
  mermaid: 'Mermaid',
  markdown: 'MarkDown',
  makefile: 'MakeFile',
  echarts: 'ECharts',
  shell: 'Shell',
  powershell: 'PowerShell',
  json: 'JSON',
  latex: 'Latex',
  svg: 'SVG',
  abc: 'ABC',
}
const getCorrectCapitalizationLanguageName = (language: string) => {
  if (!language) return 'Plain'

  if (language in capitalizationLanguageNameMap) return capitalizationLanguageNameMap[language]

  return language.charAt(0).toUpperCase() + language.substring(1)
}

// **Add code block
// Avoid error #185 (Maximum update depth exceeded.
// This can happen when a component repeatedly calls setState inside componentWillUpdate or componentDidUpdate.
// React limits the number of nested updates to prevent infinite loops.)
// Reference A: https://reactjs.org/docs/error-decoder.html?invariant=185
// Reference B1: https://react.dev/reference/react/memo
// Reference B2: https://react.dev/reference/react/useMemo
// ****
// The original error that occurred in the streaming response during the conversation:
// Error: Minified React error 185;
// visit https://reactjs.org/docs/error-decoder.html?invariant=185 for the full message
// or use the non-minified dev environment for full errors and additional helpful warnings.

const HighlightedCodeBlock = memo(
  ({
    code,
    language,
    theme,
    initial,
  }: {
    code: string
    language: string
    theme: CodeTheme
    initial?: ReactElement
  }) => {
    const [nodes, setNodes] = useState(initial)

    useLayoutEffect(() => {
      let cancelled = false

      void highlightCode({
        code,
        language,
        theme,
      })
        .then((result) => {
          if (!cancelled) setNodes(result)
        })
        .catch((error) => {
          console.error('Code highlighting failed:', error)
          if (!cancelled) setNodes(undefined)
        })

      return () => {
        cancelled = true
      }
    }, [code, language, theme])

    if (!nodes) {
      return (
        <pre
          style={{
            paddingLeft: 12,
            borderBottomLeftRadius: '10px',
            borderBottomRightRadius: '10px',
            backgroundColor: 'var(--color-components-input-bg-normal)',
            margin: 0,
            overflow: 'auto',
          }}
        >
          <code>{code}</code>
        </pre>
      )
    }

    return (
      <div
        style={{
          borderBottomLeftRadius: '10px',
          borderBottomRightRadius: '10px',
          overflow: 'auto',
        }}
        className="code-line-numbers [&_pre]:m-0! [&_pre]:rounded-t-none! [&_pre]:rounded-b-[10px]! [&_pre]:bg-components-input-bg-normal! [&_pre]:py-2!"
      >
        {nodes}
      </div>
    )
  },
)
HighlightedCodeBlock.displayName = 'HighlightedCodeBlock'

// Define ECharts event parameter types
type EChartsEventParams = {
  type: string
  seriesIndex?: number
  dataIndex?: number
  name?: string
  value?: unknown
  currentIndex?: number // Added for timeline events
  [key: string]: unknown
}

type ChartState = {
  language: string | undefined
  children: unknown
  content: string
  processed: boolean
  status: 'loading' | 'success' | 'error'
  option: EChartsOption | null
}

const initialChart: ChartState = {
  language: undefined,
  children: undefined,
  content: '',
  processed: false,
  status: 'loading',
  option: null,
}

const getNextChart = (
  prev: ChartState,
  language: string | undefined,
  children: unknown,
): ChartState => {
  const next = { ...prev, language, children }
  if (language !== 'echarts') return next

  if (!next.content) {
    next.status = 'loading'
    next.processed = false
  }

  const content = String(children).replace(/\n$/, '')
  if (next.content === content) return next
  next.content = content

  const trimmedContent = content.trim()
  if (!trimmedContent || next.processed) return next

  const isCompleteJson =
    (trimmedContent.startsWith('{') &&
      trimmedContent.endsWith('}') &&
      trimmedContent.split('{').length === trimmedContent.split('}').length) ||
    (trimmedContent.startsWith('[') &&
      trimmedContent.endsWith(']') &&
      trimmedContent.split('[').length === trimmedContent.split(']').length)
  const isIncomplete =
    trimmedContent.length < 5 ||
    (trimmedContent.startsWith('{') &&
      (!trimmedContent.endsWith('}') ||
        trimmedContent.split('{').length !== trimmedContent.split('}').length)) ||
    (trimmedContent.startsWith('[') &&
      (!trimmedContent.endsWith(']') ||
        trimmedContent.split('[').length !== trimmedContent.split(']').length)) ||
    trimmedContent.split('"').length % 2 !== 1 ||
    (trimmedContent.includes('{"') && !trimmedContent.includes('"}'))
  if (!isCompleteJson && isIncomplete) return next

  // Avoid executing arbitrary code; require valid JSON for chart options.
  try {
    const parsed = JSON.parse(trimmedContent)
    if (typeof parsed !== 'object' || parsed === null) return next
    return { ...next, status: 'success', option: parsed, processed: true }
  } catch {
    return { ...next, status: 'error', processed: true }
  }
}

export const CodeBlock: any = memo(({ inline, className, children = '', ...props }: any) => {
  const theme = useResolvedTheme()
  const [isSVG, setIsSVG] = useState(true)
  const echartsRef = useRef<EChartsReact | null>(null)
  const isInitialRenderRef = useRef<boolean>(true) // Track if this is initial render
  const chartInstanceRef = useRef<EChartsType | null>(null) // Direct reference to ECharts instance
  const resizeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null) // For debounce handling
  const chartReadyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const finishedEventsRef = useRef<{ option: EChartsOption | null; count: number }>({
    option: null,
    count: 0,
  })
  const match = /language-(\w+)/.exec(className || '')
  const language = match?.[1]
  const languageShowName = getCorrectCapitalizationLanguageName(language || '')
  const isDarkMode = theme === 'dark'
  const [chart, setChart] = useState(() => getNextChart(initialChart, language, children))
  if (chart.language !== language || (language === 'echarts' && chart.children !== children))
    setChart(getNextChart(chart, language, children))

  const clearResizeTimer = useCallback(() => {
    if (!resizeTimerRef.current) return

    clearTimeout(resizeTimerRef.current)
    resizeTimerRef.current = null
  }, [])

  const clearChartReadyTimer = useCallback(() => {
    if (!chartReadyTimerRef.current) return

    clearTimeout(chartReadyTimerRef.current)
    chartReadyTimerRef.current = null
  }, [])

  const echartsStyle = useMemo(
    () => ({
      height: '350px',
      width: '100%',
    }),
    [],
  )

  const echartsOpts = useMemo<EChartsReactProps['opts']>(
    () => ({
      renderer: 'canvas',
      width: 'auto',
    }),
    [],
  )

  // Debounce resize operations
  const debouncedResize = useCallback(() => {
    clearResizeTimer()

    resizeTimerRef.current = setTimeout(() => {
      if (chartInstanceRef.current) chartInstanceRef.current.resize()
      resizeTimerRef.current = null
    }, 200)
  }, [clearResizeTimer])

  // Handle ECharts instance initialization
  const handleChartReady = useCallback(
    (instance: EChartsType) => {
      chartInstanceRef.current = instance

      // Force resize to ensure timeline displays correctly
      clearChartReadyTimer()
      chartReadyTimerRef.current = setTimeout(() => {
        if (chartInstanceRef.current) chartInstanceRef.current.resize()
        chartReadyTimerRef.current = null
      }, 200)
    },
    [clearChartReadyTimer],
  )

  // Store event handlers in useMemo to avoid recreating them
  const echartsEvents = useMemo(
    () => ({
      finished: (_params: EChartsEventParams) => {
        if (finishedEventsRef.current.option !== chart.option)
          finishedEventsRef.current = { option: chart.option, count: 0 }

        // Limit finished event frequency to avoid infinite loops
        finishedEventsRef.current.count++
        if (finishedEventsRef.current.count > 3) {
          // Stop processing after 3 times to avoid infinite loops
          return
        }

        if (chartInstanceRef.current) {
          // Use debounced resize
          debouncedResize()
        }
      },
    }),
    [chart.option, debouncedResize],
  )

  // Handle container resize for echarts
  useEffect(() => {
    if (language !== 'echarts') return

    const handleResize = () => {
      if (chartInstanceRef.current)
        // Use debounced resize
        debouncedResize()
    }

    window.addEventListener('resize', handleResize)

    return () => {
      window.removeEventListener('resize', handleResize)
      clearResizeTimer()
      clearChartReadyTimer()
      chartInstanceRef.current = null
    }
  }, [language, debouncedResize, clearResizeTimer, clearChartReadyTimer])

  useEffect(() => {
    return () => {
      clearResizeTimer()
      clearChartReadyTimer()
      chartInstanceRef.current = null
      echartsRef.current = null
    }
  }, [clearResizeTimer, clearChartReadyTimer])

  // Cache rendered content to avoid unnecessary re-renders
  const renderCodeContent = useMemo(() => {
    const content = String(children).replace(/\n$/, '')
    switch (language) {
      case 'mermaid':
        return (
          <Suspense fallback={null}>
            <MermaidDiagram source={content} />
          </Suspense>
        )
      case 'echarts': {
        // Loading state: show loading indicator
        if (chart.status === 'loading') {
          return (
            <div
              className="dark:bg-components-input-bg-normal"
              style={{
                minHeight: '350px',
                width: '100%',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                borderBottomLeftRadius: '10px',
                borderBottomRightRadius: '10px',
                color: 'var(--color-text-secondary)',
              }}
            >
              <div
                style={{
                  marginBottom: '12px',
                  width: '24px',
                  height: '24px',
                }}
              >
                {/* Rotating spinner that works in both light and dark modes */}
                <svg
                  width="24"
                  height="24"
                  viewBox="0 0 24 24"
                  fill="none"
                  xmlns="http://www.w3.org/2000/svg"
                  style={{ animation: 'spin 1.5s linear infinite' }}
                >
                  <style>
                    {`
                      @keyframes spin {
                        0% { transform: rotate(0deg); }
                        100% { transform: rotate(360deg); }
                      }
                    `}
                  </style>
                  <circle
                    opacity="0.2"
                    cx="12"
                    cy="12"
                    r="10"
                    stroke="currentColor"
                    strokeWidth="2"
                  />
                  <path
                    d="M12 2C6.47715 2 2 6.47715 2 12"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                  />
                </svg>
              </div>
              <div
                style={{
                  fontFamily: 'var(--font-family)',
                  fontSize: '14px',
                }}
              >
                Chart loading...
              </div>
            </div>
          )
        }

        // Success state: show the chart
        if (chart.status === 'success' && chart.option) {
          return (
            <div
              style={{
                minWidth: '300px',
                minHeight: '350px',
                width: '100%',
                overflowX: 'auto',
                borderBottomLeftRadius: '10px',
                borderBottomRightRadius: '10px',
                transition: 'background-color 0.3s ease',
              }}
            >
              <ErrorBoundary>
                <ReactEcharts
                  ref={(e) => {
                    if (e && isInitialRenderRef.current) {
                      echartsRef.current = e
                      isInitialRenderRef.current = false
                    }
                  }}
                  option={chart.option}
                  style={echartsStyle}
                  theme={isDarkMode ? 'dark' : undefined}
                  opts={echartsOpts}
                  notMerge={false}
                  lazyUpdate={false}
                  onEvents={echartsEvents}
                  onChartReady={handleChartReady}
                />
              </ErrorBoundary>
            </div>
          )
        }

        // Error state: show error message
        const errorOption = {
          title: {
            text: 'ECharts error - Wrong option.',
          },
        }

        return (
          <div
            style={{
              minWidth: '300px',
              minHeight: '350px',
              width: '100%',
              overflowX: 'auto',
              borderBottomLeftRadius: '10px',
              borderBottomRightRadius: '10px',
              transition: 'background-color 0.3s ease',
            }}
          >
            <ErrorBoundary>
              <ReactEcharts
                ref={echartsRef}
                option={errorOption}
                style={echartsStyle}
                theme={isDarkMode ? 'dark' : undefined}
                opts={echartsOpts}
                notMerge={true}
              />
            </ErrorBoundary>
          </div>
        )
      }
      case 'svg':
        if (isSVG) {
          return (
            <ErrorBoundary>
              <SVGRenderer content={content} />
            </ErrorBoundary>
          )
        }
        break
      case 'abc':
        return (
          <ErrorBoundary>
            <MarkdownMusic>{content}</MarkdownMusic>
          </ErrorBoundary>
        )
      default:
        return (
          <HighlightedCodeBlock
            code={content}
            language={match?.[1] || 'text'}
            theme={isDarkMode ? 'github-dark' : 'github-light'}
          />
        )
    }
  }, [
    children,
    language,
    isSVG,
    chart,
    match,
    isDarkMode,
    echartsStyle,
    echartsOpts,
    handleChartReady,
    echartsEvents,
  ])

  if (inline || !match)
    return (
      <code {...props} className={className}>
        {children}
      </code>
    )

  return (
    <div className="relative">
      <div className="flex h-8 items-center justify-between rounded-t-[10px] border-b border-divider-subtle bg-components-input-bg-normal p-1 ps-3">
        <div className="system-xs-semibold-uppercase text-text-secondary">{languageShowName}</div>
        <div className="flex items-center gap-1">
          {language === 'svg' && (
            <Toggle
              pressed={isSVG}
              onPressedChange={setIsSVG}
              render={
                <IconButton aria-label="SVG">
                  <span
                    aria-hidden
                    className={isSVG ? 'i-ri-file-code-fill size-4' : 'i-ri-file-code-line size-4'}
                  />
                </IconButton>
              }
            />
          )}
          <CopyIcon content={String(children).replace(/\n$/, '')} />
        </div>
      </div>
      <Suspense
        fallback={
          <LoadingPlaceholder
            className={cn(
              'rounded-b-[10px] bg-components-input-bg-normal',
              language === 'echarts' ? 'h-87.5' : 'h-24',
            )}
          />
        }
      >
        {renderCodeContent}
      </Suspense>
    </div>
  )
})
CodeBlock.displayName = 'CodeBlock'
