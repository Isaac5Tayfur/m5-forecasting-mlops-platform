# Makefile (developer convenience)
#
# Official runtime for the project is the Docker Platform stack:
#   - compose.yaml + compose.platform.yaml
#   - Airflow is an optional overlay that attaches to Platform
#
# This Makefile is a thin wrapper around the canonical scripts.
# It is intended for Unix/WSL/macOS/Linux. On Windows, prefer the .bat scripts.

SHELL := /usr/bin/env bash
.ONESHELL:
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

# -----------------------------
# Flags (script-level)
# -----------------------------
NO_BUILD ?= 0
FORCE ?= 0
VOLUMES ?= 0
IMAGES ?= 0
DRY_RUN ?= 0

# Airflow overlay (optional)
AIRFLOW_BUILD ?= 0  # set to 1 to pass --build to run_airflow_up.sh

NO_BUILD_FLAG :=
FORCE_FLAG :=
VOLUMES_FLAG :=
IMAGES_FLAG :=
DRY_RUN_FLAG :=
AIRFLOW_BUILD_FLAG :=

ifeq ($(NO_BUILD),1)
NO_BUILD_FLAG := --no-build
endif
ifeq ($(FORCE),1)
FORCE_FLAG := --force
endif
ifeq ($(VOLUMES),1)
VOLUMES_FLAG := --volumes
endif
ifeq ($(IMAGES),1)
IMAGES_FLAG := --images
endif
ifeq ($(DRY_RUN),1)
DRY_RUN_FLAG := --dry-run
endif
ifeq ($(AIRFLOW_BUILD),1)
AIRFLOW_BUILD_FLAG := --build
endif

# -----------------------------
# Help
# -----------------------------
.PHONY: help
help:
	@echo ""
	@echo "Targets (Unix/WSL/macOS/Linux):"
	@echo "  platform-up          Start Platform (default: build). Use NO_BUILD=1 to skip."
	@echo "  platform-down        Stop Platform (safe default). Use VOLUMES=1 IMAGES=1 FORCE=1 DRY_RUN=1 as needed."
	@echo "  e2e-smoke            Run smoke E2E (starts Platform + runs pipeline)."
	@echo "  e2e                  Run full E2E."
	@echo "  api                  Start FastAPI service on Platform."
	@echo "  dashboard            Start Streamlit dashboard on Platform."
	@echo "  qa                   Run QA in Docker profile."
	@echo "  backtest             Run backtest in Docker profile."
	@echo "  airflow-up           Start Airflow overlay (default: no build). Use AIRFLOW_BUILD=1 to rebuild."
	@echo "  airflow-down         Stop Airflow overlay (safe). Use VOLUMES=1 FORCE=1 to remove volumes."
	@echo "  reset-docker         Project-scoped reset (no global prune). Use VOLUMES=1 IMAGES=1 FORCE=1 DRY_RUN=1 as needed."
	@echo "  open-uis             Open Platform UIs (MLflow/MinIO/API/Streamlit) if script supports it."
	@echo ""
	@echo "Examples:"
	@echo "  make e2e-smoke NO_BUILD=1"
	@echo "  make platform-down VOLUMES=1 FORCE=1"
	@echo "  make reset-docker VOLUMES=1 FORCE=1"
	@echo "  make airflow-up AIRFLOW_BUILD=1"
	@echo ""

# -----------------------------
# Canonical wrappers
# -----------------------------
.PHONY: platform-up platform-down e2e-smoke e2e api dashboard qa backtest airflow-up airflow-down reset-docker open-uis

platform-up:
	bash ./scripts/run_platform_up.sh $(NO_BUILD_FLAG)

platform-down:
	bash ./scripts/run_platform_down.sh $(DRY_RUN_FLAG) $(FORCE_FLAG) $(VOLUMES_FLAG) $(IMAGES_FLAG)

e2e-smoke:
	bash ./scripts/run_e2e_platform.sh --smoke $(NO_BUILD_FLAG)

e2e:
	bash ./scripts/run_e2e_platform.sh $(NO_BUILD_FLAG)

api:
	bash ./scripts/run_api_platform.sh $(NO_BUILD_FLAG)

dashboard:
	bash ./scripts/run_dashboard_platform.sh $(NO_BUILD_FLAG)

qa:
	bash ./scripts/run_qa_docker.sh $(NO_BUILD_FLAG)

backtest:
	bash ./scripts/run_backtest_docker.sh --folds 3 --step 28 --down $(NO_BUILD_FLAG) $(FORCE_FLAG) $(VOLUMES_FLAG) $(DRY_RUN_FLAG)

airflow-up:
	bash ./scripts/run_airflow_up.sh $(AIRFLOW_BUILD_FLAG) $(NO_BUILD_FLAG)

airflow-down:
	bash ./scripts/run_airflow_down.sh $(DRY_RUN_FLAG) $(FORCE_FLAG) $(VOLUMES_FLAG) $(IMAGES_FLAG)

reset-docker:
	bash ./scripts/reset_docker.sh $(DRY_RUN_FLAG) $(FORCE_FLAG) $(VOLUMES_FLAG) $(IMAGES_FLAG)

open-uis:
	bash ./scripts/open_platform_uis.sh
