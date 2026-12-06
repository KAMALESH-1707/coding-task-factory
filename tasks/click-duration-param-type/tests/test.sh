#!/bin/bash
# Verifier: restore original tests, add hidden feature tests, run, grade.
set -u
mkdir -p /logs/verifier
cd /app
# Anti-tamper: any edits the agent made to existing tests are discarded.
git checkout -q cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 -- tests
git clean -fdq -- tests
cp /tests/feature/test_tf_duration_param_type.py /app/tests/test_tf_duration_param_type.py
export PYTHONPATH=/tests${PYTHONPATH:+:$PYTHONPATH}
export TF_REPORT=/logs/verifier/test_results.json
python -m pytest -p no:cacheprovider -p tf_report_plugin -q tests \
  > /logs/verifier/pytest_output.txt 2>&1
python /tests/grade.py --report "$TF_REPORT" \
  --f2p /tests/fail_to_pass.json --p2p /tests/pass_to_pass.json \
  --out /logs/verifier/reward.txt --details /logs/verifier/grade.json
