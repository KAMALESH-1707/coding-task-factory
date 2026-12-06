.PHONY: setup replay live harbor dashboard report test

setup:
	python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt

replay:            ## full pipeline from recorded model answers (no API key)
	python -m taskfactory run --provider replay --run-id replay-$$(date +%H%M%S)

live:              ## fresh model calls (needs an API key, see README)
	python -m taskfactory run --provider litellm --refresh --run-id live-$$(date +%H%M%S)

harbor:            ## official nop/oracle validation in Docker
	python -m taskfactory harbor

dashboard:
	python -m taskfactory dashboard

report:
	python -m taskfactory report

test:
	python -m pytest -q tests/
