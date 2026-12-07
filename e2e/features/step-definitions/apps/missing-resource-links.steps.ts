import type { DifyWorld } from '../../support/world.ts'
import { randomUUID } from 'node:crypto'
import { Then, When } from '@cucumber/cucumber'
import { waitForAppsConsole } from '../../../support/apps.ts'
import { waitForKnowledgeConsole } from '../../../support/knowledge.ts'

const resourceRoutes = {
  app: 'app',
  'knowledge base': 'datasets',
} as const

type MissingResource = keyof typeof resourceRoutes

const toMissingResource = (resource: string): MissingResource => {
  if (resource in resourceRoutes) return resource as MissingResource
  throw new Error(`Unsupported resource "${resource}".`)
}

// The browser retries a failed detail request before it redirects.
const REDIRECT_TIMEOUT = 30_000

When(
  'I open the {string} page of a missing {string}',
  async function (this: DifyWorld, page: string, resource: string) {
    const route = resourceRoutes[toMissingResource(resource)]
    await this.getPage().goto(`/${route}/${randomUUID()}/${page}`)
  },
)

Then('I should be back on the {string} list', async function (this: DifyWorld, resource: string) {
  const page = this.getPage()
  if (toMissingResource(resource) === 'app') await waitForAppsConsole(page, REDIRECT_TIMEOUT)
  else await waitForKnowledgeConsole(page, REDIRECT_TIMEOUT)
})
