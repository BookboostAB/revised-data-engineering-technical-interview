.PHONY: data check

data:
	python3 scripts/generate_dataset.py

check:
	python3 -m pytest -q tests
