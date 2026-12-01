import { afterEach } from 'vitest'
import { captureStoryFailureScreenshot } from './vitest.storybook-screenshot'

afterEach(async (context) => {
  if (context.task.result?.state === 'fail') {
    await captureStoryFailureScreenshot(context)
  }
})
