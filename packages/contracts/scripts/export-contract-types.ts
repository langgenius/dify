import type { Surface } from '../render.ts'
import { loadSurface } from '../load.ts'

// Read by the OpenAPI content mapper through `surfaces/*.openapi-types`.
const { typescript } = loadSurface(process.argv[2] as Surface)
process.stdout.write(JSON.stringify({ typescript }))
