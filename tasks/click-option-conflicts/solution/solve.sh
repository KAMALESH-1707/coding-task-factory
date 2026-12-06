#!/bin/bash
# Oracle: apply the reference implementation.
set -euo pipefail
cd /app
git apply --whitespace=nowarn /solution/solution.patch
