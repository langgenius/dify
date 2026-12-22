import type { RouterUtils } from '@orpc/tanstack-query'
import type { ConsoleClient } from './index'

// Types of `#console-client`. At runtime the import resolves to `routes.openapi-source`, which the
// OpenAPI Vite plugin compiles into one module per namespace so unused operations are dropped.
export declare const api: ConsoleClient
export declare const query: RouterUtils<ConsoleClient>
