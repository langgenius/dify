import type { Plugin } from 'vite'
import path from 'node:path'
import { navigationEntries } from '../site/navigation'
import { compareNavigation, readContentPages } from './navigation-check'

function docsChecks(): Plugin {
  return {
    name: 'dify-ui-docs:checks',
    buildStart() {
      const problems = compareNavigation(
        navigationEntries,
        readContentPages(path.resolve('content')),
      )
      if (problems.length > 0) this.error(`[navigation]\n${problems.join('\n')}`)
    },
  }
}

export { docsChecks }
