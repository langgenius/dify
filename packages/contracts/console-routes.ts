/** Console operations by client path. A leaf is the method and path, such as `GET /apps`. */
export type ConsoleRoutes = { [member: string]: ConsoleRoutes | string }
