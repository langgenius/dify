// @vitest-environment node

import { createExternalAgentDetail } from '@/test/console/external-agents'
import { toExternalAgentOverview } from '../../model'

it.each([
  ['https://agents.example.test/docs', 'https://agents.example.test/docs'],
  ['http://agents.example.test/docs', 'http://agents.example.test/docs'],
  ['ftp://agents.example.test/docs', null],
  ['data:text/html,documentation', null],
  ['/relative/docs', null],
  [undefined, null],
])('validates the provider documentation URL %s', (documentationUrl, expected) => {
  const detail = createExternalAgentDetail()
  detail.connection.card = { documentationUrl }
  expect(toExternalAgentOverview(detail).documentationUrl).toBe(expected)
})
