import type { Surface } from '../render.ts'
import { renderDeclarations } from '../declarations.ts'
import { loadSurface } from '../load.ts'

// Read by the OpenAPI content mapper through `surfaces/*.openapi-types`.
const surface = process.argv[2] as Surface
const rendered = loadSurface(surface)
process.stdout.write(
  JSON.stringify({
    types: { typescript: rendered.typescript },
    modules: { typescript: renderDeclarations(surface, rendered) },
  }),
)
