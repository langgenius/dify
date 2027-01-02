package migrations

import "embed"

// FS embeds all Atlas-managed SQL migration files for optional startup application.
//
//go:embed *.sql
var FS embed.FS
