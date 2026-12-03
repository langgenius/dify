import type { RunnerTestCase, TestContext } from 'vitest'
import { recordArtifact } from 'vitest'
import { page, server } from 'vitest/browser'

type RepeatRetryState = {
  repeatCount: number
  retryCountBase: number
}

const capturedAttemptsByResult = new WeakMap<object, Set<string>>()
const repeatRetryStateByTaskId = new Map<string, RepeatRetryState>()

/**
 * Resolve the 0-based retry index within the current repeat so filenames and failure
 * screenshot artifacts match Vitest's reporter even when `--retry` and `--repeats` combine.
 */
function resolveRepeatRetryIndex(task: RunnerTestCase, repeats: number): number {
  const attempts = task.result?.attempts
  const totalRetryCount = task.result?.retryCount ?? 0

  if (Array.isArray(attempts)) {
    const retryIndex = attempts.filter((attempt) => attempt.repeatIndex === repeats).length
    repeatRetryStateByTaskId.set(task.id, {
      repeatCount: repeats,
      retryCountBase: totalRetryCount - retryIndex,
    })
    return retryIndex
  }

  const state = repeatRetryStateByTaskId.get(task.id)
  if (!state || state.repeatCount !== repeats || totalRetryCount < state.retryCountBase) {
    repeatRetryStateByTaskId.set(task.id, {
      repeatCount: repeats,
      retryCountBase: totalRetryCount,
    })
    return 0
  }

  return totalRetryCount - state.retryCountBase
}

function normalizeSlashes(value: string): string {
  return value.replaceAll('\\', '/')
}

function getThemeDirectory(projectName: string | undefined): string {
  const baseName = projectName?.replace(/\s*\([^)]*\)$/, '').trim()
  if (baseName === 'storybook-dark') return 'storybook-dark'
  if (!baseName || baseName === 'storybook' || baseName.startsWith('storybook:')) {
    return 'storybook'
  }
  return baseName.replaceAll(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '')
}

function getPackageRelativeStoryPath(filepath: string, root: string): string {
  const normalizedFile = normalizeSlashes(filepath)
  const normalizedRoot = normalizeSlashes(root).replace(/\/+$/, '')

  if (normalizedRoot && normalizedFile.startsWith(`${normalizedRoot}/`)) {
    return normalizedFile.slice(normalizedRoot.length + 1)
  }

  return normalizedFile.replace(/^[a-z]:/i, '').replace(/^\/+/, '')
}

function getFailureScreenshotFilename(
  task: RunnerTestCase,
  retry: number,
  repeats: number,
): string {
  const baseName = (task.fullTestName || task.name).replaceAll(/\W/g, '-')
  const retryAllowed = typeof task.retry === 'number' ? task.retry : (task.retry?.count ?? 0)

  if (!retryAllowed && !task.repeats) {
    return `${baseName}.png`
  }

  return `${baseName}-${repeats}-${retry}.png`
}

/**
 * Capture and attach a Storybook failure screenshot scoped by theme project and
 * package-relative story path so stories in `index.stories.tsx` or across themes never collide.
 */
export async function captureStoryFailureScreenshot(context: TestContext): Promise<void> {
  const { task } = context
  const repeats = task.result?.repeatCount ?? 0
  const retry = resolveRepeatRetryIndex(task, repeats)

  if (document.body.clientHeight <= 0) return

  const attemptKey = `${repeats}:${retry}`
  const attemptScope = task.result ?? task

  let capturedAttempts = capturedAttemptsByResult.get(attemptScope)
  if (capturedAttempts?.has(attemptKey)) return

  if (!capturedAttempts) {
    capturedAttempts = new Set()
    capturedAttemptsByResult.set(attemptScope, capturedAttempts)
  }
  capturedAttempts.add(attemptKey)

  const attachmentsDir = normalizeSlashes(server.config.attachmentsDir).replace(/\/+$/, '')
  const themeDir = getThemeDirectory(server.config.name)
  const relativeStoryPath = getPackageRelativeStoryPath(task.file.filepath, server.config.root)
  const filename = getFailureScreenshotFilename(task, retry, repeats)
  const targetPath = `${attachmentsDir}/failure-screenshots/${themeDir}/${relativeStoryPath}/${filename}`

  try {
    const screenshotPath = await page.screenshot({
      path: targetPath,
      timeout: server.config.browser.providerOptions?.actionTimeout ?? 5_000,
    })

    await recordArtifact(task, {
      type: 'internal:failureScreenshot',
      attachments: [
        {
          contentType: 'image/png',
          path: screenshotPath,
          originalPath: screenshotPath,
        },
      ],
      retryIndex: retry,
      repeatIndex: repeats,
    })
  } catch (error) {
    console.error('[vitest] Failed to capture story failure screenshot', error)
  }
}
