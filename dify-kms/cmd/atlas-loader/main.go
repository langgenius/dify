package main

import (
	"fmt"
	"io"
	"os"

	"ariga.io/atlas-provider-gorm/gormschema"
	"github.com/langgenius/dify/dify-kms/internal/db"
)

// Outputs the PostgreSQL DDL derived from dify-kms GORM models for Atlas external schema inspection.
func main() {
	stmts, err := gormschema.New("postgres").Load(
		&db.SigningKey{},
		&db.AppRole{},
		&db.SessionRecord{},
	)
	if err != nil {
		fmt.Fprintf(os.Stderr, "failed to load gorm schema: %v\n", err)
		os.Exit(1)
	}
	_, _ = io.WriteString(os.Stdout, stmts)
}
