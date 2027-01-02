data "external_schema" "gorm" {
  program = [
    "go",
    "run",
    "./cmd/atlas-loader",
  ]
}

env "gorm" {
  src = data.external_schema.gorm.url
  dev = "docker://postgres/15/dev?search_path=public"
  migration {
    dir = "file://migrations"
  }
  format {
    migrate {
      diff = "{{ sql . \"  \" }}"
    }
  }
}

env "local" {
  url = getenv("KMS_DATABASE_URL")
  migration {
    dir = "file://migrations"
  }
}
