PYTHON ?= python3
UV ?= uv

.PHONY: setup dev api ingest preprocess profile weak-label annotations-export splits train-baselines evaluate evaluate-cross-city export-onnx benchmark-inference test lint build
setup:
	$(UV) sync --extra dev
	cd apps/web && pnpm install

dev:
	$(UV) run uvicorn scopeatlas.api:app --app-dir pipelines --reload --host 0.0.0.0 --port 8000

api:
	$(UV) run uvicorn scopeatlas.api:app --app-dir pipelines --host 0.0.0.0 --port 8000

ingest:
	$(UV) run scopeatlas sources
	@echo 'Choose a source ID from the list, then run: uv run scopeatlas ingest <source-id>'

preprocess:
	@$(UV) run scopeatlas preprocess $(INPUT) $(if $(OUTPUT),--output $(OUTPUT),)

profile:
	@$(UV) run python scripts/profile_dataset.py $(INPUT)

weak-label:
	@$(UV) run scopeatlas weak-label $(INPUT) $(if $(OUTPUT),--output $(OUTPUT),)

annotations-export:
	@$(UV) run scopeatlas export-reviewed $(if $(OUTPUT),--output $(OUTPUT),)

splits:
	@$(UV) run scopeatlas splits $(INPUT)

train-baselines:
	@$(UV) run scopeatlas train $(ANNOTATIONS) $(if $(OUTPUT),--output $(OUTPUT),)


evaluate:
	@$(UV) run scopeatlas evaluate $(ANNOTATIONS)

evaluate-cross-city:
	@$(UV) run scopeatlas evaluate $(ANNOTATIONS) --group municipality_id

export-onnx:
	@test -n "$(FAMILY)" -a -n "$(SOURCE)" -a -n "$(CONFIG)" -a -n "$(SAMPLES)" -a -n "$(OUTPUT)" || (echo 'Set FAMILY, SOURCE, CONFIG, SAMPLES and OUTPUT'; exit 1)
	$(UV) run --extra export $(if $(filter sentence-transformer,$(FAMILY)),--extra sentence-export,) scopeatlas export-onnx --family "$(FAMILY)" --source "$(SOURCE)" --config "$(CONFIG)" --samples "$(SAMPLES)" --output "$(OUTPUT)" $(if $(SOURCE_FORMAT),--source-format "$(SOURCE_FORMAT)",) $(if $(HEAD),--head "$(HEAD)",)


benchmark-inference:
	@$(UV) run python scripts/benchmark_rules.py

test:
	$(UV) run pytest
	cd services/api && go test ./...
	cd services/inference && cargo test --locked

lint:
	$(UV) run ruff check pipelines tests scripts
	cd apps/web && pnpm lint && pnpm exec tsc --noEmit

build:
	cd apps/web && pnpm build
	cd services/api && go build ./...
	cd services/inference && cargo build --release --locked
