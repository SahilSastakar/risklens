.PHONY: test lint fmt tf-init plan apply teardown load

test:
	uv run pytest -q --cov=risklens

lint:
	uv run ruff check src tests && uv run ruff format --check src tests && terraform -chdir=infra fmt -check -recursive

fmt:
	uv run ruff format src tests && uv run ruff check --fix src tests && terraform -chdir=infra fmt -recursive

# Local Terraform uses your az login. CI uses OIDC with the same remote state.
tf-init:
	terraform -chdir=infra init -reconfigure -backend-config=backend.hcl

plan:
	terraform -chdir=infra plan -var-file=local.tfvars

# Deletes everything Terraform made. The registry, state and resource groups stay.
teardown:
	terraform -chdir=infra destroy -var-file=local.tfvars

# make load URL=https://<scorer> RPS=100 DURATION=60 NAME=run1
load:
	uv run python -m risklens.generator.loadgen --url $(URL)/v1/score --rps $(RPS) \
	  --duration $(DURATION) --out evidence/load/$(NAME).json --labels data/labels.jsonl
