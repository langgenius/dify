import { describe, expect, it } from 'vite-plus/test'
import { generateMetadata as generateConnectMetadata } from '../connect/page'
import { generateMetadata as generatePipelineMetadata } from '../create-from-pipeline/page'
import { generateMetadata as generateCreateMetadata } from '../create/page'
import { generateMetadata as generateNewKnowledgeMetadata } from '../new/create/page'

describe('dataset creation document titles', () => {
  it.each([
    [generateConnectMetadata, 'Connect to an external knowledge base'],
    [generateCreateMetadata, 'Create a ready-to-use knowledge base'],
    [generatePipelineMetadata, 'Build a custom knowledge base'],
    [generateNewKnowledgeMetadata, 'Create Agent Knowledge Base'],
  ])('provides localized route metadata', async (generateMetadata, expectedTitle) => {
    await expect(generateMetadata()).resolves.toMatchObject({ title: expectedTitle })
  })
})
