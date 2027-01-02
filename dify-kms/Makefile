.PHONY: test build migrate-diff migrate-hash migrate-validate migrate-apply migrate-status

test:
	go test -race -count=1 ./...

build:
	go build -o bin/dify-kms ./cmd/dify-kms
	go build -o bin/kms-init ./cmd/kms-init

migrate-diff:
	atlas migrate diff $(NAME) --env gorm

migrate-hash:
	atlas migrate hash --dir file://migrations

migrate-validate:
	atlas migrate validate --dir file://migrations

migrate-apply:
	atlas migrate apply --env local

migrate-status:
	atlas migrate status --env local
